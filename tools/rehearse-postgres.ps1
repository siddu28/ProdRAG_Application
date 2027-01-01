# Run from the project root on Windows. No cloud connection or live database writes.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$live = 'enterprise-rag-postgres'
$temp = 'synaptra-check-' + [guid]::NewGuid().ToString('N')
$dir = New-Item -ItemType Directory -Force -Path storage/backups
$path = Join-Path $dir.FullName ("enterprise-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + ".dump.dpapi")
function Read-Catalog($container) {
    $query = @'
SELECT format('SELECT %L, count(*), md5(string_agg(md5(to_jsonb(t)::text), '''' ORDER BY md5(to_jsonb(t)::text))) FROM public.%I t;',tablename,tablename)
FROM pg_tables WHERE schemaname='public' ORDER BY tablename
\gexec
SELECT relkind,relname FROM pg_class WHERE relnamespace='public'::regnamespace ORDER BY 1,2;
SELECT sequencename,last_value FROM pg_sequences WHERE schemaname='public' ORDER BY 1;
SELECT proname,md5(pg_get_functiondef(oid)) FROM pg_proc WHERE pronamespace='public'::regnamespace ORDER BY 1;
SELECT conname,md5(pg_get_constraintdef(oid)) FROM pg_constraint WHERE connamespace='public'::regnamespace ORDER BY 1,2;
'@
    $rows = $query | docker exec -i $container psql -XqAt -v ON_ERROR_STOP=1 -U rag -d enterprise_rag
    if ($LASTEXITCODE -or !$rows) { throw 'Catalog check failed' }
    return $rows
}
function Start-DatabaseTool($arguments, $writing) {
    $p = New-Object System.Diagnostics.Process
    $p.StartInfo.FileName = (Get-Command docker.exe).Source
    $p.StartInfo.Arguments = $arguments
    $p.StartInfo.UseShellExecute = $false
    $p.StartInfo.RedirectStandardInput = $writing
    $p.StartInfo.RedirectStandardOutput = !$writing
    $p.StartInfo.CreateNoWindow = $true
    [void]$p.Start()
    return $p
}
$before = Read-Catalog $live
$dump = Start-DatabaseTool "exec $live pg_dump -U rag -Fc --no-acl enterprise_rag" $false
$buffer = New-Object System.IO.MemoryStream
$dump.StandardOutput.BaseStream.CopyTo($buffer)
$dump.WaitForExit()
if ($dump.ExitCode -or !$buffer.Length) { throw 'Dump failed' }
$scope = [Security.Cryptography.DataProtectionScope]::CurrentUser
$encrypted = [Security.Cryptography.ProtectedData]::Protect($buffer.ToArray(),$null,$scope)
if (Test-Path -LiteralPath $path) { throw 'Backup already exists' }
[IO.File]::WriteAllBytes($path,$encrypted)
Write-Output $path
$bytes = [Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($path),$null,$scope)
$id = docker run --pull never --rm -d --network none --name $temp --tmpfs /var/lib/postgresql/data:rw,size=384m -e POSTGRES_USER=rag -e POSTGRES_DB=enterprise_rag -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine
if ($LASTEXITCODE -or !$id) { throw 'Cannot start isolated PostgreSQL' }
try {
    for ($i=0; $i -lt 45; $i++) {
        docker exec $id pg_isready -q -h 127.0.0.1 -U rag -d enterprise_rag
        if (!$LASTEXITCODE) { break }
        Start-Sleep 1
    }
    if ($LASTEXITCODE) { throw 'Restore database unavailable' }
    $restore = Start-DatabaseTool "exec -i $id pg_restore --single-transaction --no-owner --no-acl -U rag -d enterprise_rag" $true
    $restore.StandardInput.BaseStream.Write($bytes,0,$bytes.Length)
    $restore.StandardInput.Close()
    $restore.WaitForExit()
    if ($restore.ExitCode) { throw 'Restore failed' }
    $after = Read-Catalog $id
    if (Compare-Object $before $after) { throw 'Data or schema differed. Check concurrent writes and retry while idle.' }
    $after | Where-Object { $_ -match '^[a-z_]+\|\d+\|(\w{32})?$' } | ForEach-Object { ($_ -split '\|')[0..1] -join ' ' }
    Write-Output 'Restore and comparison passed'
} finally {
    docker stop --time 5 $id | Out-Null
    if ($LASTEXITCODE) { Write-Warning "Check isolated container $temp" }
}
