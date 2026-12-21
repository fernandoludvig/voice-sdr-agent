"""Local stand-in for the Vercel deployment: serves index.html and /api/call_token on 127.0.0.1:8765.

    uv run python scripts/web_dev.py
"""

import os
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

from dotenv import load_dotenv

HERE = Path(__file__).resolve().parents[1] / "web"  # kept out of web/: Vercel treats a server.py there as the app
load_dotenv(HERE.parent / ".env")
sys.path.insert(0, str(HERE / "api"))
from call_token import handler  # noqa: E402


class Local(handler):
    def do_GET(self) -> None:
        if self.path.startswith("/api/call_token"):
            return super().do_GET()
        if self.path not in ("/", "/index.html"):
            return self.send_error(404)
        body = (HERE / "index.html").read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8765"))
    print(f"http://{host}:{port}")
    ThreadingHTTPServer((host, port), Local).serve_forever()
