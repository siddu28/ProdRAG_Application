"""Install the pinned public ONNX export. Runtime never downloads weights."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from time import sleep

ROOT = Path(__file__).resolve().parents[2] / "storage/models/injection"
URL = ("https://huggingface.co/protectai/deberta-v3-base-prompt-injection-v2/resolve/"
       "90c9989b1a342275dd0d1a95aad283c04e075671/onnx/")
FILES = {
    "tokenizer.json": (8648886, "752fe5f0d5678ad563e1bd2ecc1ddf7a3ba7e2024d0ac1dba1a72975e26dff2f"),
    "model.onnx": (738563188, "f0ea7f239f765aedbde7c9e163a7cb38a79c5b8853d3f76db5152172047b228c"),
}


def valid(path):
    size, digest = FILES[path.name]
    if not path.is_file() or path.stat().st_size != size:
        return False
    check = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            check.update(block)
    return check.hexdigest() == digest


def install(name):
    import requests
    target = ROOT / name
    if valid(target):
        return
    total, digest = FILES[name]
    step = 8 * 1024**2
    def fetch(start):
        stop = min(start + step, total)
        part = ROOT / f"{name}.{start}.part"
        if part.exists() and part.stat().st_size == stop-start:
            return part
        for attempt in range(4):
            try:
                res = requests.get(URL + name, headers={"Range": f"bytes={start}-{stop-1}"}, timeout=90)
                res.raise_for_status()
                if len(res.content) != stop-start:
                    raise ValueError("Incorrect download length")
                part.write_bytes(res.content)
                return part
            except (requests.RequestException, ValueError):
                if attempt == 3:
                    raise RuntimeError(f"Download failed at {start}") from None
                sleep(2 ** attempt)
    with ThreadPoolExecutor(max_workers=8) as pool:
        parts = list(pool.map(fetch, range(0, total, step)))
    temp = target.with_suffix(".download")
    check = sha256()
    with temp.open("wb") as stream:
        for part in parts:
            block = part.read_bytes()
            check.update(block)
            stream.write(block)
    for part in parts:
        part.unlink()
    if check.hexdigest() != digest:
        temp.unlink()
        raise RuntimeError("Invalid model digest")
    temp.replace(target)


if __name__ == "__main__":
    ROOT.mkdir(parents=True, exist_ok=True)
    for filename in FILES:
        install(filename)
        print("Verified", filename, flush=True)
