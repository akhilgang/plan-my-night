import base64
import hashlib

from recipe_cart.swiggy.auth import Tokens, make_pkce
from recipe_cart.tracer import scrub


def test_pkce_s256():
    v, c = make_pkce()
    assert 43 <= len(v) <= 128
    assert c == base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()


def test_tokens_repr_hides_secret():
    t = Tokens(access_token="SECRET", refresh_token="R", expires_at=0)
    assert "SECRET" not in repr(t) and t.needs_refresh()


def test_scrub_hashes_ids_and_coords():
    out = scrub({"addressId": "a1", "query": "gelato", "items": [{"lat": 12.9, "spinId": "x"}]})
    assert out["query"] == "gelato" and out["addressId"].startswith("h:")
    assert out["items"][0]["lat"].startswith("h:") and out["items"][0]["spinId"] == "x"


def test_secrets_dir_is_at_repo_root():
    from pathlib import Path

    from recipe_cart.swiggy import auth
    assert auth.SECRETS_DIR == Path(__file__).resolve().parent.parent / ".secrets"
