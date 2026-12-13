import os
from pathlib import Path
from dotenv import load_dotenv

SERVICE_DIR = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")
TRANSCRIPTS_DIR = SERVICE_DIR / "transcripts"


def db_path() -> Path:
    p = Path(os.getenv("SCOPE_DB_PATH", "data/scope.db"))
    return p if p.is_absolute() else ROOT / p
