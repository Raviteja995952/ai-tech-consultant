import os
from pathlib import Path
from dotenv import load_dotenv

SERVICE_DIR = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def db_path() -> Path:
    if os.getenv("VERCEL") and not os.getenv("KB_DB_PATH"):
        # Vercel's deployment filesystem is read-only: use ephemeral /tmp, seeded from the bundled index.
        tmp = Path("/tmp/knowledge.db")
        seed = SERVICE_DIR / "seed" / "knowledge.db"
        if not tmp.exists() and seed.exists():
            import shutil
            shutil.copyfile(seed, tmp)
        return tmp
    p = Path(env("KB_DB_PATH", "data/knowledge.db"))
    return p if p.is_absolute() else ROOT / p


SITEMAP_URL = env("SITEMAP_URL", "https://support.brilliantdirectories.com/support/sitemap.xml")
USER_AGENT = "AITechConsultant-KnowledgeBrain/1.0 (+educational capstone crawler)"
