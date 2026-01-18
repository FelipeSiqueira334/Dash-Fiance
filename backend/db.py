import os
from pathlib import Path

from dotenv import find_dotenv, load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker


def _load_env() -> None:
    """
    Load environment variables from the nearest .env file.
    Ensures loading works whether the process starts from repo root or backend/.
    """
    env_path = os.getenv("ENV_FILE")
    if env_path:
        load_dotenv(env_path)
        return

    # Look for .env starting from project root and walking upwards.
    found = find_dotenv(".env", raise_error_if_not_found=False)
    if not found:
        # Fallback: look relative to backend/ (two levels up covers common layouts).
        candidate = Path(__file__).resolve().parents[1] / ".env"
        if candidate.exists():
            load_dotenv(candidate)
        return

    load_dotenv(found)


_load_env()

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not set. Check your .env configuration.")

# For Supabase, sslmode=require is recommended; ensure it's included in DATABASE_URL.
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
