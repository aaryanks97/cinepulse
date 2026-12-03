import os

from dotenv import load_dotenv

load_dotenv()


def get(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def require(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"Missing required setting {name}. Copy .env.example to .env and fill it in.")
    return value


DB_PATH = get("DB_PATH", "cinepulse.db")
SITE_DIR = get("SITE_DIR", "dist")
REVIEW_MODEL = get("REVIEW_MODEL", "claude-haiku-5-5")
