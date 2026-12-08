"""One-time: mint a Spotify refresh token for the pipeline and the site.

1. In the Spotify developer dashboard, create an app and add the redirect URI
   http://127.0.0.1:8888/callback  (Spotify no longer accepts "localhost").
2. SPOTIFY_CLIENT_ID=... SPOTIFY_CLIENT_SECRET=... python scripts/spotify_auth.py
3. Approve in the browser. The refresh token prints here. Put it in the
   soundpulse repo secrets and the site's Vercel env as SPOTIFY_REFRESH_TOKEN.

Stdlib only. Nothing is written to disk.
"""

import base64
import http.server
import json
import os
import secrets
import urllib.parse
import urllib.request
import webbrowser

REDIRECT = "http://127.0.0.1:8888/callback"
SCOPES = "user-read-recently-played user-top-read user-read-currently-playing user-read-playback-state"


def main():
    cid, secret = os.environ["SPOTIFY_CLIENT_ID"], os.environ["SPOTIFY_CLIENT_SECRET"]
    state = secrets.token_urlsafe(16)
    url = "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode(
        {"client_id": cid, "response_type": "code", "redirect_uri": REDIRECT, "scope": SCOPES, "state": state})
    got = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            got.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Done - you can close this tab.")

        def log_message(self, *a):
            pass

    print(f"Opening Spotify to approve access…\n{url}\n")
    webbrowser.open(url)
    srv = http.server.HTTPServer(("127.0.0.1", 8888), H)
    while "code" not in got and "error" not in got:
        srv.handle_request()
    if got.get("state") != state or "code" not in got:
        raise SystemExit(f"authorization failed: {got}")

    basic = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    req = urllib.request.Request("https://accounts.spotify.com/api/token",
                                 data=urllib.parse.urlencode({"grant_type": "authorization_code",
                                                              "code": got["code"], "redirect_uri": REDIRECT}).encode(),
                                 headers={"Authorization": f"Basic {basic}"})
    tok = json.loads(urllib.request.urlopen(req).read())
    print("SPOTIFY_REFRESH_TOKEN=" + tok["refresh_token"])


if __name__ == "__main__":
    main()
