
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "suvd_auth", Path(__file__).with_name("suvd-auth.py")
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_safe_redirect():
    assert mod.safe_redirect(None) == "/"
    assert mod.safe_redirect("/") == "/"
    assert mod.safe_redirect("/desktop") == "/desktop"
    assert mod.safe_redirect("//evil.example") == "/"
    assert mod.safe_redirect("https://evil.example/") == "/"
    assert mod.safe_redirect("/\\evil") == "/"
    assert mod.safe_redirect("/_suvd-auth/login") == "/"
    assert mod.safe_redirect("/ok?x=1") == "/ok?x=1"


def test_token_roundtrip():
    import time
    secret = b"x" * 32
    token = mod.make_token("suvd", secret, now=int(time.time()))
    assert mod.parse_token(token, secret) == "suvd"
    assert mod.parse_token(token + "x", secret) is None
    assert mod.parse_token(token, b"y" * 32) is None
    expired = mod.make_token("suvd", secret, now=0)
    # TTL is 30 days; now=0 expired long ago relative to current time
    assert mod.parse_token(expired, secret) is None


if __name__ == "__main__":
    test_safe_redirect()
    test_token_roundtrip()
    print("ok")
