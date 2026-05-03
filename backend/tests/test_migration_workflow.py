from __future__ import annotations

from sqlalchemy import create_engine, text

from app.migrations import cli, runner


def test_get_schema_status_reports_pending_versions_when_history_missing(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    migrations = (
        runner.Migration(version="001", description="first", statements=[]),
        runner.Migration(version="002", description="second", statements=[]),
    )
    monkeypatch.setattr(runner, "MIGRATIONS", migrations)

    status = runner.get_schema_status(engine)

    assert status.schema_history_present is False
    assert status.pending_versions == ("001", "002")
    assert status.compatible is False


def test_get_schema_status_reports_compatible_when_all_versions_are_applied(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    migrations = (
        runner.Migration(version="001", description="first", statements=[]),
        runner.Migration(version="002", description="second", statements=[]),
    )
    monkeypatch.setattr(runner, "MIGRATIONS", migrations)

    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE schema_migrations (
                    version VARCHAR(128) PRIMARY KEY,
                    description TEXT NOT NULL,
                    applied_at TEXT
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO schema_migrations (version, description, applied_at)
                VALUES ('001', 'first', '2026-03-12T00:00:00Z'),
                       ('002', 'second', '2026-03-12T00:00:01Z')
                """
            )
        )

    status = runner.get_schema_status(engine)

    assert status.schema_history_present is True
    assert status.pending_versions == ()
    assert status.unexpected_versions == ()
    assert status.latest_code_version == "002"
    assert status.latest_applied_version == "002"
    assert status.compatible is True


def test_require_schema_compatible_raises_when_migrations_are_pending(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    migrations = (
        runner.Migration(version="001", description="first", statements=[]),
        runner.Migration(version="002", description="second", statements=[]),
    )
    monkeypatch.setattr(runner, "MIGRATIONS", migrations)

    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE schema_migrations (
                    version VARCHAR(128) PRIMARY KEY,
                    description TEXT NOT NULL,
                    applied_at TEXT
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO schema_migrations (version, description, applied_at)
                VALUES ('001', 'first', '2026-03-12T00:00:00Z')
                """
            )
        )

    try:
        runner.require_schema_compatible(engine)
    except runner.SchemaCompatibilityError as exc:
        assert "pending migrations: 002" in str(exc)
    else:
        raise AssertionError("expected schema compatibility failure")


def test_migration_cli_migrate_invokes_runner(monkeypatch, capsys):
    called = {"migrate": False}

    def fake_run_migrations(engine):
        called["migrate"] = True

    monkeypatch.setattr(cli, "run_migrations", fake_run_migrations)

    exit_code = cli.main(["migrate"])
    captured = capsys.readouterr()

    assert exit_code == 0
    assert called["migrate"] is True
    assert "[migrations] completed" in captured.out
