"""GET /api/call_token -> {"url", "token"} for a fresh LiveKit room. A Vercel Python function; scripts/web_dev.py
serves the same handler locally. The per-caller and monthly caps live in the worker (sdr.voice), keyed by
the identity minted here.
"""

import json
import os
import uuid
from datetime import timedelta
from http.server import BaseHTTPRequestHandler

from livekit import api


def caller_identity(forwarded_for: str | None, peer_ip: str, trust_proxy: bool) -> str:
    """Behind the host's proxy the real client is the last X-Forwarded-For entry (earlier ones are client-supplied)."""
    if trust_proxy and forwarded_for:
        return "web:" + forwarded_for.split(",")[-1].strip()
    return "web:" + peer_ip


def mint(identity: str) -> dict:
    token = (api.AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
             .with_identity(identity).with_ttl(timedelta(minutes=10))
             .with_grants(api.VideoGrants(room_join=True, room=f"call-{uuid.uuid4().hex[:8]}")).to_jwt())
    return {"url": os.environ["LIVEKIT_URL"], "token": token}


class handler(BaseHTTPRequestHandler):  # Vercel's Python runtime looks for this exact name
    def do_GET(self) -> None:
        trust_proxy = os.environ.get("VERCEL") == "1" or os.environ.get("TRUST_PROXY") == "1"
        identity = caller_identity(self.headers.get("X-Forwarded-For"), self.client_address[0], trust_proxy)
        body = json.dumps(mint(identity)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
