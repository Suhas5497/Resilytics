import os
import socket
from pathlib import Path
from urllib.parse import quote_plus

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker


def _strip_optional_quotes(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        return text[1:-1]
    return text


def _load_local_env() -> None:
    """
    Load repo-local .env files for developer commands.
    Existing environment variables always take precedence.
    """
    candidates = [
        Path(__file__).resolve().parents[2] / ".env",
        Path(__file__).resolve().parents[1] / ".env",
    ]
    for env_path in candidates:
        if not env_path.exists() or not env_path.is_file():
            continue
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            name = key.strip().removeprefix("export ").strip()
            if not name or os.getenv(name) is not None:
                continue
            os.environ[name] = _strip_optional_quotes(value)
        break


_load_local_env()


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if value:
        return value
    raise RuntimeError(f"Missing required environment variable: {name}")


def resolve_database_url() -> str:
    configured = os.getenv("DATABASE_URL")
    if configured:
        return configured

    db_user = _required_env("DB_USER")
    db_password = _required_env("DB_PASSWORD")
    db_name = _required_env("DB_NAME")
    docker_host = os.getenv("DB_HOST_DOCKER", "db")
    local_host = os.getenv("DB_HOST_LOCAL", "localhost")
    db_port = os.getenv("DB_PORT", "5433")

    encoded_user = quote_plus(db_user)
    encoded_password = quote_plus(db_password)
    encoded_db_name = quote_plus(db_name)

    docker_url = f"postgresql://{encoded_user}:{encoded_password}@{docker_host}:{db_port}/{encoded_db_name}"
    local_url = f"postgresql://{encoded_user}:{encoded_password}@{local_host}:{db_port}/{encoded_db_name}"

    try:
        socket.gethostbyname(docker_host)
        return docker_url
    except socket.gaierror:
        return local_url


DATABASE_URL = resolve_database_url()

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=1800,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
