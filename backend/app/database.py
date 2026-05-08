import os
import socket
from pathlib import Path
from urllib.parse import quote_plus

# ── DATABASE_URL resolution — must happen before engine creation ──────────────
#
# Priority:
#   1. DATABASE_URL env var (Railway / Render / any managed host)
#      - "postgres://" is rewritten to "postgresql://" for SQLAlchemy psycopg2.
#   2. Individual DB_USER / DB_PASSWORD / DB_NAME vars (local Docker dev).
#      - Tries the Docker service hostname first; falls back to localhost.

def _strip_optional_quotes(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        return text[1:-1]
    return text


def _load_local_env() -> None:
    """
    Load repo-local .env files for developer commands run outside Docker.
    Existing environment variables (injected by Railway / Render / Docker)
    always take precedence — this never overwrites a variable that is already
    set in the process environment.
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


def _resolve_database_url() -> str:
    """
    Return a SQLAlchemy-compatible PostgreSQL URL.

    Checks DATABASE_URL first so Railway / Render deploys work without any
    additional variables.  Falls back to individual DB_* vars for local Docker.
    """
    raw = os.getenv("DATABASE_URL", "").strip()

    if raw:
        # Railway and older Heroku-style providers emit "postgres://" which
        # SQLAlchemy's psycopg2 dialect does not accept — rewrite to
        # "postgresql://" (synchronous psycopg2, compatible with create_engine).
        if raw.startswith("postgres://"):
            raw = raw.replace("postgres://", "postgresql://", 1)
        return raw

    # ── Local Docker fallback ─────────────────────────────────────────────────
    def _req(name: str) -> str:
        val = os.getenv(name, "").strip()
        if not val:
            raise RuntimeError(
                f"Missing required environment variable: {name}\n"
                "Set DATABASE_URL for managed deployments, or set DB_USER / "
                "DB_PASSWORD / DB_NAME for local Docker development."
            )
        return val

    db_user = _req("DB_USER")
    db_password = _req("DB_PASSWORD")
    db_name = _req("DB_NAME")
    docker_host = os.getenv("DB_HOST_DOCKER", "db")
    local_host = os.getenv("DB_HOST_LOCAL", "localhost")
    db_port = os.getenv("DB_PORT", "5433")

    encoded_user = quote_plus(db_user)
    encoded_password = quote_plus(db_password)
    encoded_db_name = quote_plus(db_name)

    docker_url = (
        f"postgresql://{encoded_user}:{encoded_password}"
        f"@{docker_host}:{db_port}/{encoded_db_name}"
    )
    local_url = (
        f"postgresql://{encoded_user}:{encoded_password}"
        f"@{local_host}:{db_port}/{encoded_db_name}"
    )

    try:
        socket.gethostbyname(docker_host)
        return docker_url
    except socket.gaierror:
        return local_url


from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = _resolve_database_url()

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=1800,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
