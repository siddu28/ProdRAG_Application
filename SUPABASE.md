# Synaptra PostgreSQL migration

## Local rehearsal completed on 2027-01-01

The source runs PostgreSQL 16.15 with 29 public tables, three application
functions and only the standard plpgsql extension. The local rehearsal
restored a database dump into an isolated PostgreSQL 16 instance. All table
counts and aggregate row checksums matched, along with relation names and
kinds, sequence values, function definitions and constraints. This checks
data transfer on PostgreSQL 16. Supabase permissions, network latency and
target version compatibility still need testing.

Run `./tools/rehearse-postgres.ps1` from the project root in Windows
PowerShell with Docker Desktop running and the application idle. It creates
a timestamped backup in `storage/backups`, decrypts the file into memory,
restores it into a network-isolated disposable database and stops that
container. Concurrent writes can cause a comparison failure. The script
never restores into the source. The backup is protected with current-user
Windows DPAPI. Keep the same Windows profile available. Arrange a separate
portable encrypted backup before decommissioning this machine.

The archive includes sensitive user records and authentication state.
Keep it private. Ownership, database roles and grants need separate setup.
Qdrant vectors, original files, Redis and server secrets live outside this
archive. Preserve those systems and keep document and user IDs unchanged.

## Before switching

1. Provision a fresh Supabase project. Keep application tables inaccessible
   to the Data API and untrusted roles. Review default privileges on views
   and functions before copying data. Keep existing Synaptra authentication.
2. Make the pool in `app/services/database.py` configurable. Retain the local
   default. Use verified TLS and the direct connection or session pooler
   for psycopg prepared statements and LangGraph. Check connection limits.
3. Test a schema restore and sanitized data in staging first. Check grants,
   login, access isolation between departments, document history, chat
   persistence, checkpoint resume, and the latency of a complete request.
4. Pause writes and take a fresh final snapshot. Restore only application
   objects into the prepared target. Preserve IDs and sequences. Verify
   counts and checksums before accepting traffic. Plan session invalidation
   and reissue pending invitations if required.
5. Keep local PostgreSQL intact. While writes remain paused, switch the
   backend and run read-only checks. Revert the connection if checks fail.
   Once cloud writes begin, reconcile those changes before any rollback.

[Supabase migration guide](https://supabase.com/docs/guides/platform/migrating-to-supabase/postgres)
and [Data API security](https://supabase.com/docs/guides/database/hardening-data-api).
