"""Serves the call page and mints a LiveKit token for a fresh room. The per-caller and daily caps live in the
worker's entrypoint (sdr.voice), keyed by the identity set here.

    uv run python web/server.py     # HOST/PORT from env, default 127.0.0.1:8765
"""

import json
import os
import uuid
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dotenv import load_dotenv
from livekit import api

HERE = Path(__file__).parent
load_dotenv(HERE.parent / ".env")


def caller_identity(forwarded_for: str | None, peer_ip: str, trust_proxy: bool) -> str:
    """Behind the host's proxy the real client is the last X-Forwarded-For entry (earlier ones are client-supplied)."""
    if trust_proxy and forwarded_for:
        return "web:" + forwarded_for.split(",")[-1].strip()
    return "web:" + peer_ip


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/token":
            identity = caller_identity(self.headers.get("X-Forwarded-For"), self.client_address[0],
                                       os.environ.get("TRUST_PROXY") == "1")
            token = (api.AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
                     .with_identity(identity).with_ttl(timedelta(minutes=10))
                     .with_grants(api.VideoGrants(room_join=True, room=f"call-{uuid.uuid4().hex[:8]}")).to_jwt())
            self._send(json.dumps({"url": os.environ["LIVEKIT_URL"], "token": token}).encode(), "application/json")
        elif self.path in ("/", "/index.html"):
            self._send((HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        else:
            self.send_error(404)

    def _send(self, body: bytes, ctype: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8765"))
    print(f"http://{host}:{port}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
