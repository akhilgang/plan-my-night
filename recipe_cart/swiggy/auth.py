"""Swiggy MCP OAuth 2.1 + PKCE (docs: /builders/docs/start/authenticate).

- Dynamic Client Registration at POST /auth/register (RFC 7591), cached in .secrets/.
- Authorization code + PKCE S256, redirect to http://localhost (allowed for local dev).
- Token exchange + refresh at POST /auth/token with a JSON body.
- Refresh tokens rotate: always persist the latest one.
- Tokens go to the OS keyring when one is usable, else .secrets/tokens.json (chmod 600).

Nothing in this module ever prints or logs a token.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import stat
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]  # repo root
SECRETS_DIR = ROOT / ".secrets"
CLIENT_FILE = SECRETS_DIR / "client.json"
TOKEN_FILE = SECRETS_DIR / "tokens.json"
PENDING_FILE = SECRETS_DIR / "pending_auth.json"

KEYRING_SERVICE = "plan-my-night.swiggy-mcp"
KEYRING_USER = "tokens"
SCOPE = "mcp:tools"
REFRESH_MARGIN_S = 60  # docs: refresh proactively when <= 60s remain


def base_url() -> str:
    return os.environ.get("SWIGGY_MCP_BASE", "https://mcp.swiggy.com").rstrip("/")


def redirect_uri() -> str:
    return os.environ.get("SWIGGY_OAUTH_REDIRECT", "http://localhost:8765/callback")


# ---------------------------------------------------------------- file helpers


def _write_private(path: Path, data: dict) -> None:
    SECRETS_DIR.mkdir(mode=0o700, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


# ---------------------------------------------------------------- PKCE


def make_pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


# ---------------------------------------------------------------- token store


@dataclass
class Tokens:
    access_token: str
    refresh_token: str | None
    expires_at: float
    scope: str | None = None

    @classmethod
    def from_response(cls, body: dict) -> "Tokens":
        return cls(
            access_token=body["access_token"],
            refresh_token=body.get("refresh_token"),
            expires_at=time.time() + float(body.get("expires_in", 0)),
            scope=body.get("scope"),
        )

    def needs_refresh(self) -> bool:
        return time.time() >= self.expires_at - REFRESH_MARGIN_S

    def __repr__(self) -> str:  # never leak tokens via repr/logging
        return f"Tokens(expires_at={self.expires_at:.0f}, scope={self.scope!r}, access_token=***)"


class TokenStore:
    """Keyring first (when TOKEN_STORE=keyring and a real backend exists), file fallback."""

    def __init__(self, backend: str | None = None):
        self.backend = backend or os.environ.get("TOKEN_STORE", "keyring")
        if self.backend == "keyring" and not self._keyring_usable():
            self.backend = "file"

    @staticmethod
    def _keyring_usable() -> bool:
        try:
            import keyring
            from keyring.backends import fail

            return not isinstance(keyring.get_keyring(), fail.Keyring)
        except Exception:
            return False

    def load(self) -> Tokens | None:
        raw: dict | None
        if self.backend == "keyring":
            import keyring

            s = keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
            raw = json.loads(s) if s else None
        else:
            raw = _read_json(TOKEN_FILE)
        return Tokens(**raw) if raw else None

    def save(self, t: Tokens) -> None:
        data = t.__dict__.copy()
        if self.backend == "keyring":
            import keyring

            keyring.set_password(KEYRING_SERVICE, KEYRING_USER, json.dumps(data))
        else:
            _write_private(TOKEN_FILE, data)

    def clear(self) -> None:
        if self.backend == "keyring":
            import keyring

            try:
                keyring.delete_password(KEYRING_SERVICE, KEYRING_USER)
            except Exception:
                pass
        TOKEN_FILE.unlink(missing_ok=True)


# ---------------------------------------------------------------- OAuth flow


class AuthError(RuntimeError):
    pass


def discover(client: httpx.Client) -> dict:
    r = client.get(f"{base_url()}/.well-known/oauth-authorization-server")
    r.raise_for_status()
    return r.json()


def register_client(client: httpx.Client, meta: dict, redirect: str) -> dict:
    """DCR, cached per redirect URI. The client_id is not a secret (public client, auth method none)."""
    cached = _read_json(CLIENT_FILE)
    if cached and redirect in cached.get("redirect_uris", []):
        return cached
    r = client.post(
        meta["registration_endpoint"],
        json={
            "client_name": "plan-my-night (local)",
            "redirect_uris": [redirect],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": SCOPE,
        },
    )
    if r.status_code >= 400:
        raise AuthError(f"client registration failed: HTTP {r.status_code} {r.text[:300]}")
    reg = r.json()
    reg.setdefault("redirect_uris", [redirect])
    _write_private(CLIENT_FILE, reg)
    return reg


def start_authorization(redirect: str | None = None) -> str:
    """Create PKCE + state, persist them (private), and return the URL the user must open."""
    redirect = redirect or redirect_uri()
    with httpx.Client(timeout=20) as c:
        meta = discover(c)
        reg = register_client(c, meta, redirect)
    verifier, challenge = make_pkce()
    state = secrets.token_urlsafe(24)
    _write_private(
        PENDING_FILE,
        {"verifier": verifier, "state": state, "redirect": redirect, "client_id": reg["client_id"],
         "token_endpoint": meta["token_endpoint"], "created": time.time()},
    )
    q = urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": reg["client_id"],
            "redirect_uri": redirect,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "scope": SCOPE,
        }
    )
    return f"{meta['authorization_endpoint']}?{q}"


def start_session_authorization(redirect: str) -> tuple[str, dict]:
    """Start OAuth without writing PKCE state to disk; caller keeps pending in its session."""
    with httpx.Client(timeout=20) as c:
        meta = discover(c)
        reg = register_client(c, meta, redirect)
    verifier, challenge = make_pkce()
    state = secrets.token_urlsafe(24)
    pending = {"verifier": verifier, "state": state, "redirect": redirect,
               "client_id": reg["client_id"], "token_endpoint": meta["token_endpoint"],
               "created": time.time()}
    q = urllib.parse.urlencode({"response_type": "code", "client_id": reg["client_id"],
        "redirect_uri": redirect, "code_challenge": challenge, "code_challenge_method": "S256",
        "state": state, "scope": SCOPE})
    return f"{meta['authorization_endpoint']}?{q}", pending


def finish_session_authorization(callback_url_or_query: str, pending: dict,
                                 store: TokenStore) -> Tokens:
    """Exchange a hosted callback using session-held PKCE state and token storage."""
    parsed = urllib.parse.urlparse(callback_url_or_query)
    params = urllib.parse.parse_qs(parsed.query or callback_url_or_query.lstrip("?"))
    if "error" in params:
        raise AuthError("Swiggy authorization was denied")
    code = (params.get("code") or [None])[0]
    state = (params.get("state") or [None])[0]
    if not code:
        raise AuthError("Swiggy callback did not include an authorization code")
    if not pending or state != pending.get("state"):
        raise AuthError("Login expired or state did not match; start login again")
    with httpx.Client(timeout=20) as c:
        r = c.post(pending["token_endpoint"], json={"grant_type": "authorization_code",
            "code": code, "code_verifier": pending["verifier"],
            "redirect_uri": pending["redirect"], "client_id": pending["client_id"]})
    if r.status_code >= 400:
        raise AuthError(f"Swiggy token exchange failed (HTTP {r.status_code})")
    tokens = Tokens.from_response(r.json())
    store.save(tokens)
    return tokens


class SessionTokenStore:
    """TokenStore interface backed by the current Streamlit browser session."""
    def __init__(self, session_state):
        self.session_state = session_state
        self.backend = "streamlit-session"

    def load(self) -> Tokens | None:
        raw = self.session_state.get("swiggy_tokens")
        return Tokens(**raw) if raw else None

    def save(self, tokens: Tokens) -> None:
        self.session_state["swiggy_tokens"] = tokens.__dict__.copy()

    def clear(self) -> None:
        self.session_state.pop("swiggy_tokens", None)


def finish_authorization(callback_url_or_query: str, store: TokenStore | None = None) -> Tokens:
    """Exchange the code from the redirect URL. The auth code lives only 120s and is single-use."""
    pending = _read_json(PENDING_FILE)
    if not pending:
        raise AuthError("no pending authorization — run with --start first")
    parsed = urllib.parse.urlparse(callback_url_or_query)
    params = urllib.parse.parse_qs(parsed.query or callback_url_or_query.lstrip("?"))
    if "error" in params:
        raise AuthError(f"authorization denied: {params.get('error')} {params.get('error_description', '')}")
    code = (params.get("code") or [None])[0]
    state = (params.get("state") or [None])[0]
    if not code:
        raise AuthError("no ?code= in the URL")
    if state != pending["state"]:
        raise AuthError("state mismatch — possible CSRF or a stale URL; start again")
    with httpx.Client(timeout=20) as c:
        r = c.post(
            pending["token_endpoint"],
            json={
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": pending["verifier"],
                "redirect_uri": pending["redirect"],
                "client_id": pending["client_id"],
            },
        )
    if r.status_code >= 400:
        # error body is OAuth-shaped ({error, error_description}); contains no token
        raise AuthError(f"token exchange failed: HTTP {r.status_code} {r.text[:300]}")
    tokens = Tokens.from_response(r.json())
    (store or TokenStore()).save(tokens)
    PENDING_FILE.unlink(missing_ok=True)
    return tokens


def refresh(tokens: Tokens, store: TokenStore) -> Tokens:
    if not tokens.refresh_token:
        raise AuthError("no refresh token — run scripts/auth_login.py")
    client_id = (_read_json(CLIENT_FILE) or {}).get("client_id")
    body = {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token}
    if client_id:
        body["client_id"] = client_id
    with httpx.Client(timeout=20) as c:
        r = c.post(f"{base_url()}/auth/token", json=body)
    if r.status_code >= 400:
        raise AuthError(f"refresh failed: HTTP {r.status_code} — run scripts/auth_login.py again")
    new = Tokens.from_response(r.json())
    if not new.refresh_token:
        new.refresh_token = tokens.refresh_token
    store.save(new)  # refresh tokens rotate — persist the latest
    return new


class SwiggyAuth(httpx.Auth):
    """httpx auth: attaches the bearer, refreshes proactively and once on a 401."""

    def __init__(self, store: TokenStore | None = None):
        self.store = store or TokenStore()
        self._tokens = self.store.load()
        if not self._tokens:
            raise AuthError("not logged in — run: uv run python scripts/auth_login.py")

    def _fresh(self) -> Tokens:
        assert self._tokens
        if self._tokens.needs_refresh():
            self._tokens = refresh(self._tokens, self.store)
        return self._tokens

    def auth_flow(self, request: httpx.Request):
        request.headers["Authorization"] = f"Bearer {self._fresh().access_token}"
        response = yield request
        if response.status_code == 401:
            self._tokens = refresh(self._tokens, self.store)  # type: ignore[arg-type]
            request.headers["Authorization"] = f"Bearer {self._tokens.access_token}"
            yield request
