"""The call page and its token endpoint as one WSGI app: Vercel's Python entrypoint (index.py, `app`), and
scripts/web_dev.py serves the same app locally. The per-caller and monthly caps live in the worker
(sdr.voice), keyed by the identity minted here.

    GET /                -> index.html
    GET /api/call_token  -> {"url", "token"} for a fresh LiveKit room
"""

import json
import os
import uuid
from datetime import timedelta
from pathlib import Path

from livekit import api

PAGE = Path(__file__).parent / "index.html"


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


def app(environ: dict, start_response):
    path = environ.get("PATH_INFO", "/")
    if path.startswith("/api/call_token"):
        trust_proxy = os.environ.get("VERCEL") == "1" or os.environ.get("TRUST_PROXY") == "1"
        identity = caller_identity(environ.get("HTTP_X_FORWARDED_FOR"), environ.get("REMOTE_ADDR", ""), trust_proxy)
        body, ctype = json.dumps(mint(identity)).encode(), "application/json"
    elif path in ("/", "/index.html"):
        body, ctype = PAGE.read_bytes(), "text/html; charset=utf-8"
    else:
        start_response("404 Not Found", [("Content-Type", "text/plain")])
        return [b"not found"]
    start_response("200 OK", [("Content-Type", ctype), ("Cache-Control", "no-store")])
    return [body]
