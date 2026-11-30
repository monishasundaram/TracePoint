from app.security.passwords import hash_password, validate_password_policy, verify_password


def test_hash_and_verify():
    h = hash_password("a-Long-Passphrase-42")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "a-Long-Passphrase-42")
    assert not verify_password(h, "wrong-passphrase-42")


def test_verify_garbage_hash_is_false_not_exception():
    assert verify_password("not-a-hash", "whatever") is False


def test_policy_accepts_good_password():
    assert validate_password_policy("correct horse battery staple", "a@b.com") == []


def test_policy_rejects_problems():
    assert validate_password_policy("short")
    assert validate_password_policy("password123")
    assert validate_password_policy("aaaaaaaaaaaaaaaa")
    assert validate_password_policy("investigator@example.com", "investigator@example.com")