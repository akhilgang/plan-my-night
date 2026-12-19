"""Log in to Swiggy MCP (OAuth 2.1 + PKCE, Dynamic Client Registration).

Local (default): opens your browser, catches the redirect on http://localhost:8765/callback.
    uv run python scripts/auth_login.py

Headless/remote (two steps; the auth code expires after 120 s):
    uv run python scripts/auth_login.py --start
      -> open the printed URL, log in with phone + OTP. The browser then goes to
         http://localhost:8765/callback?code=...&state=... and shows "can't connect".
         That's expected: copy the full URL from the address bar.
    uv run python scripts/auth_login.py --finish '<that URL>'

Other:  --status (expiry only, never the token)   --logout
"""

from __future__ import annotations

import argparse
import http.server
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from recipe_cart.swiggy.auth import (  # noqa: E402
    AuthError,
    TokenStore,
    finish_authorization,
    redirect_uri,
    start_authorization,
)


def _local_flow() -> None:
    redirect = redirect_uri()
    u = urllib.parse.urlparse(redirect)
    got: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if urllib.parse.urlparse(self.path).path != u.path:
                self.send_response(404)
                self.end_headers()
                return
            got["url"] = self.path
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h3>Logged in. You can close this tab.</h3>")

        def log_message(self, *a):  # keep the code out of the console
            pass

    server = http.server.HTTPServer(("127.0.0.1", u.port or 80), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = start_authorization(redirect)
    print("Opening the Swiggy login page. If it doesn't open, visit:\n\n  " + url + "\n")
    webbrowser.open(url)
    deadline = time.time() + 300
    while "url" not in got and time.time() < deadline:
        time.sleep(0.2)
    server.shutdown()
    if "url" not in got:
        raise AuthError("timed out waiting for the redirect")
    _done(finish_authorization(got["url"]))


def _done(tokens) -> None:
    store = TokenStore()
    print(f"Logged in. Token stored in {store.backend}; expires {time.ctime(tokens.expires_at)}; "
          f"scope={tokens.scope}")


def main() -> int:
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--start", action="store_true", help="headless step 1: print the login URL")
    g.add_argument("--finish", metavar="REDIRECT_URL", help="headless step 2: exchange the code")
    g.add_argument("--status", action="store_true")
    g.add_argument("--logout", action="store_true")
    a = p.parse_args()
    try:
        if a.start:
            print(start_authorization())
        elif a.finish:
            _done(finish_authorization(a.finish))
        elif a.status:
            t = TokenStore().load()
            print("not logged in" if not t else
                  f"logged in ({TokenStore().backend}); access token expires {time.ctime(t.expires_at)}"
                  f"{' — refresh due' if t.needs_refresh() else ''}")
        elif a.logout:
            TokenStore().clear()
            print("local tokens removed")
        else:
            _local_flow()
    except AuthError as e:
        print(f"auth error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
