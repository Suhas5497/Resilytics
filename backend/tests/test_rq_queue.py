from app.services.queue import rq_queue


def test_worker_class_uses_simple_worker_when_fork_is_unavailable(monkeypatch):
    monkeypatch.delenv("RQ_WORKER_CLASS", raising=False)
    monkeypatch.delattr(rq_queue.os, "fork", raising=False)

    assert rq_queue._worker_class() is rq_queue.SimpleWorker


def test_worker_class_honors_standard_override(monkeypatch):
    monkeypatch.setenv("RQ_WORKER_CLASS", "standard")
    monkeypatch.delattr(rq_queue.os, "fork", raising=False)

    assert rq_queue._worker_class() is rq_queue.Worker


def test_worker_class_honors_simple_override(monkeypatch):
    monkeypatch.setenv("RQ_WORKER_CLASS", "simple")

    assert rq_queue._worker_class() is rq_queue.SimpleWorker


def test_death_penalty_class_uses_timer_when_sigalrm_is_unavailable(monkeypatch):
    monkeypatch.delenv("RQ_DEATH_PENALTY_CLASS", raising=False)
    monkeypatch.delattr(rq_queue.signal, "SIGALRM", raising=False)

    assert rq_queue._death_penalty_class() is rq_queue.TimerDeathPenalty


def test_death_penalty_class_honors_signal_override(monkeypatch):
    monkeypatch.setenv("RQ_DEATH_PENALTY_CLASS", "signal")
    monkeypatch.delattr(rq_queue.signal, "SIGALRM", raising=False)

    assert rq_queue._death_penalty_class() is rq_queue.UnixSignalDeathPenalty
