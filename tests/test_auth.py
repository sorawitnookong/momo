import pytest

from momo.auth import Auth, TooManyTries


def test_round_trip(tmp_path):
    a = Auth(tmp_path / "auth.json")
    assert not a.is_set
    a.set_password("correct horse")
    assert "correct horse" not in (tmp_path / "auth.json").read_text(encoding="utf-8")
    b = Auth(tmp_path / "auth.json")
    token = b.login("correct horse", "x")
    assert b.valid(token) and not b.valid("nope") and not b.valid(None)
    b.logout(token)
    assert not b.valid(token)


def test_guessing_is_slowed_per_address(tmp_path):
    now = [100.0]
    a = Auth(tmp_path / "auth.json", clock=lambda: now[0])
    a.set_password("correct horse")
    for _ in range(5):
        assert a.login("bad", "1") is None
    with pytest.raises(TooManyTries):
        a.login("correct horse", "1")
    assert a.login("correct horse", "2")
    now[0] += 61
    assert a.login("correct horse", "1")
