from app.auth import hash_password, password_needs_rehash, verify_password


def test_verify_accepts_legacy_but_valid_hash_iterations():
    password = "Admin@123"
    stored = hash_password(password, iterations=10000)
    assert verify_password(password, stored)
    assert password_needs_rehash(stored)


def test_verify_rejects_too_low_iterations():
    password = "Admin@123"
    stored = hash_password(password, iterations=5000)
    assert not verify_password(password, stored)
