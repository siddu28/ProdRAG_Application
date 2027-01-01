"""Prepare isolated Docker credentials once without touching existing user data."""
from pathlib import Path
from secrets import token_hex


def main():
    storage = Path(__file__).resolve().parents[1] / "storage"
    for model in ("injection/model.onnx", "injection/tokenizer.json",
                  "bge/model_optimized.onnx", "bge/tokenizer.json", "bm25/english.txt"):
        if not (storage / "models" / model).is_file():
            raise SystemExit(f"Required model file missing: {model}")
    folder = storage / "docker"
    folder.mkdir(mode=0o700, exist_ok=True)
    for name in ("pg_password", "redis_password"):
        path = folder / name
        if not path.exists():
            with path.open("x", encoding="ascii") as dest:
                dest.write(token_hex(32))
        if not path.read_text(encoding="ascii").strip():
            raise SystemExit(f"Empty secret file: {name}")
    print("Model files present. Isolated database and cache secrets ready.")


if __name__ == "__main__":
    main()
