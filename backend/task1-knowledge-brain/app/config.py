import os
from pathlib import Path
from dotenv import load_dotenv

SERVICE_DIR = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def db_path() -> Path:
    p = Path(env("KB_DB_PATH", "data/knowledge.db"))
    return p if p.is_absolute() else ROOT / p


SITEMAP_URL = env("SITEMAP_URL", "https://support.brilliantdirectories.com/support/sitemap.xml")
USER_AGENT = "AITechConsultant-KnowledgeBrain/1.0 (+educational capstone crawler)"
