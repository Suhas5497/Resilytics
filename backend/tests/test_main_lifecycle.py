import asyncio

from app import main


def test_app_uses_lifespan_instead_of_deprecated_event_hooks():
    assert main.app.router.on_startup == []
    assert main.app.router.on_shutdown == []


def test_lifespan_runs_startup_and_shutdown_in_order(monkeypatch):
    events: list[str] = []

    def fake_verify_database_schema(app):
        app.state.schema_status = object()
        events.append("schema")

    def fake_recover_orphan_jobs():
        events.append("recover")

    def fake_start_scheduler(app):
        app.state.scheduler_started = True
        events.append("scheduler")

    def fake_shutdown_services(app):
        events.append("shutdown")

    monkeypatch.setattr(main, "_verify_database_schema", fake_verify_database_schema)
    monkeypatch.setattr(main, "recover_orphan_jobs", fake_recover_orphan_jobs)
    monkeypatch.setattr(main, "_start_embedded_scheduler", fake_start_scheduler)
    monkeypatch.setattr(main, "_shutdown_embedded_services", fake_shutdown_services)

    async def run_lifespan():
        async with main.lifespan(main.app):
            assert main.app.state.startup_complete is True
            assert main.app.state.schema_compatible is True
            assert main.app.state.scheduler_started is True
            assert events == ["schema", "recover", "scheduler"]
        assert events == ["schema", "recover", "scheduler", "shutdown"]

    asyncio.run(run_lifespan())


def test_lifespan_fails_when_schema_is_incompatible(monkeypatch):
    def fake_verify_database_schema(app):
        raise RuntimeError("schema mismatch")

    monkeypatch.setattr(main, "_verify_database_schema", fake_verify_database_schema)

    async def run_lifespan():
        async with main.lifespan(main.app):
            raise AssertionError("lifespan should not yield when schema verification fails")

    try:
        asyncio.run(run_lifespan())
    except RuntimeError as exc:
        assert "schema mismatch" in str(exc)
    else:
        raise AssertionError("expected schema verification failure")
