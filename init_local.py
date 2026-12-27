"""Generate local Docker credentials once, without displaying them."""
from pathlib import Path
from secrets import token_hex

if __name__ == "__main__":
    path = Path("storage/services.env")
    path.parent.mkdir(exist_ok=True)
    if not path.exists():
        with path.open("x", encoding="utf8") as f:
            for key in ("RAG_PG_PASSWORD", "RAG_REDIS_PASSWORD"):
                f.write(f"{key}={token_hex(32)}\n")
