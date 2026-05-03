from app.services.assistant.assistant_rate_limit import load_assistant_rate_limit_policy


def test_assistant_rate_limit_policy_reads_environment(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "120")
    monkeypatch.setenv("ASSISTANT_CHAT_RATE_LIMIT_PER_MIN", "17")
    monkeypatch.setenv("RATE_LIMIT_ASSISTANT_TENANT_REQUESTS_PER_WINDOW", "91")

    policy = load_assistant_rate_limit_policy()

    assert policy.window_seconds == 120
    assert policy.user_requests_per_window == 17
    assert policy.tenant_requests_per_window == 91
