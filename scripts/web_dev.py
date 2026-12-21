"""Local stand-in for the Vercel deployment: serves web/index.py's WSGI app on 127.0.0.1:8765.

    uv run python scripts/web_dev.py
"""

import os
import sys
from pathlib import Path
from wsgiref.simple_server import make_server

from dotenv import load_dotenv

WEB = Path(__file__).resolve().parents[1] / "web"  # kept out of web/: Vercel would take a server there as the app
load_dotenv(WEB.parent / ".env")
sys.path.insert(0, str(WEB))
from index import app  # noqa: E402

if __name__ == "__main__":
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8765"))
    print(f"http://{host}:{port}")
    make_server(host, port, app).serve_forever()
