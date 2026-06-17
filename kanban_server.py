#!/usr/bin/env python3
"""
kanban_server.py  —  Backend server for the Banking Project Task Tracker.

Place all three files in the same folder:
    kanban.html
    kanban_data.json
    kanban_server.py

Then run:
    python kanban_server.py

Options:
    --port  5000          Port to listen on (default: 5000)
    --data  kanban_data.json  Path to the JSON data file
    --no-patch            Skip auto-save injection into kanban.html

API Endpoints:
    GET  /             Serves kanban.html
    GET  /api/data     Returns full board state (tasks + history)
    POST /api/data     Saves incoming JSON to kanban_data.json
    GET  /api/history  Returns history array only
    GET  /api/status   Returns task counts per column
    POST /api/clear    Resets the board to empty
"""

import argparse
import json
import os
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

# ── Constants ─────────────────────────────────────────────────────────────

DEFAULT_PORT      = 5000
DEFAULT_DATA_FILE = "kanban_data.json"
HTML_FILE         = "kanban.html"

EMPTY_BOARD = {"tasks": [], "history": []}

COLUMNS = ("todo", "progress", "done", "hold")

# ── File helpers ──────────────────────────────────────────────────────────

def load_data(path: str) -> dict:
    """Load board state from JSON file. Returns empty board on any error."""
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
                # Ensure both keys always exist
                data.setdefault("tasks",   [])
                data.setdefault("history", [])
                return data
        except (json.JSONDecodeError, IOError) as exc:
            _log("WARN", f"Could not read {path}: {exc} — starting fresh")
    return dict(EMPTY_BOARD)


def save_data(path: str, data: dict) -> None:
    """Persist board state to JSON file."""
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    _log("SAVE", f"{path}  ({len(data.get('tasks', []))} tasks, "
                 f"{len(data.get('history', []))} history entries)")


def read_html(path: str) -> bytes:
    """Read kanban.html as bytes. Returns a fallback message if missing."""
    if os.path.exists(path):
        with open(path, "rb") as fh:
            return fh.read()
    return (
        b"<h1>kanban.html not found</h1>"
        b"<p>Place <code>kanban.html</code> in the same directory as "
        b"<code>kanban_server.py</code> and restart.</p>"
    )


def _log(tag: str, msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {tag:<6} {msg}")


# ── Request handler ───────────────────────────────────────────────────────

class KanbanHandler(BaseHTTPRequestHandler):
    """Handles all HTTP requests for the kanban board."""

    def log_message(self, fmt, *args):  # silence default access log
        pass

    # ── Helpers ───────────────────────────────────────────────────────────

    def _send(self, code: int, content_type: str, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type",                content_type)
        self.send_header("Content-Length",              str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods","GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers","Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        body = json.dumps(obj, indent=2, ensure_ascii=False).encode()
        self._send(code, "application/json", body)

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length) if length else b""

    def _path(self) -> str:
        return self.path.split("?")[0].rstrip("/")

    # ── OPTIONS ───────────────────────────────────────────────────────────

    def do_OPTIONS(self):  # noqa: N802
        self._send(204, "text/plain", b"")

    # ── GET ───────────────────────────────────────────────────────────────

    def do_GET(self):  # noqa: N802
        p = self._path()

        if p in ("", "/"):
            body = read_html(HTML_FILE)
            self._send(200, "text/html; charset=utf-8", body)
            _log("GET", f"/ → served {HTML_FILE} ({len(body)} bytes)")

        elif p == "/api/data":
            data = load_data(self.server.data_file)
            self._json(200, data)
            _log("GET", f"/api/data → {len(data['tasks'])} tasks")

        elif p == "/api/history":
            data = load_data(self.server.data_file)
            history = data.get("history", [])
            self._json(200, history)
            _log("GET", f"/api/history → {len(history)} entries")

        elif p == "/api/status":
            data  = load_data(self.server.data_file)
            tasks = data.get("tasks", [])
            counts = {col: sum(1 for t in tasks if t.get("status") == col)
                      for col in COLUMNS}
            payload = {
                "total":     len(tasks),
                "counts":    counts,
                "data_file": os.path.abspath(self.server.data_file),
                "server":    "online"
            }
            self._json(200, payload)
            _log("GET", f"/api/status → {payload['total']} total tasks")

        else:
            self._json(404, {"error": f"Not found: {self.path}"})
            _log("GET", f"404 {self.path}")

    # ── POST ──────────────────────────────────────────────────────────────

    def do_POST(self):  # noqa: N802
        p = self._path()

        if p == "/api/data":
            raw = self._body()
            try:
                incoming = json.loads(raw)
            except json.JSONDecodeError as exc:
                self._json(400, {"error": f"Invalid JSON: {exc}"})
                _log("POST", f"400 /api/data — bad JSON: {exc}")
                return

            if not isinstance(incoming.get("tasks"), list):
                self._json(400, {"error": "'tasks' must be a list"})
                _log("POST", "400 /api/data — missing tasks list")
                return

            # Stamp a server-side auto-save entry into history
            incoming.setdefault("history", [])
            incoming["history"].insert(0, {
                "action": "Auto-saved by server",
                "time":   datetime.now().strftime("%d/%m/%Y, %H:%M:%S")
            })

            save_data(self.server.data_file, incoming)
            self._json(200, {"ok": True, "saved": len(incoming["tasks"])})
            _log("POST", f"/api/data → saved {len(incoming['tasks'])} tasks")

        elif p == "/api/clear":
            save_data(self.server.data_file, dict(EMPTY_BOARD))
            self._json(200, {"ok": True, "message": "Board cleared"})
            _log("POST", "/api/clear → board reset")

        else:
            self._json(404, {"error": f"Not found: {self.path}"})
            _log("POST", f"404 {self.path}")


# ── Custom server (carries data_file path) ────────────────────────────────

class KanbanServer(HTTPServer):
    def __init__(self, address: tuple, handler, data_file: str):
        super().__init__(address, handler)
        self.data_file = data_file


# ── Auto-save patch ───────────────────────────────────────────────────────

PATCH_MARKER = "/* __KANBAN_AUTOSAVE__ */"

def patch_html_autosave(port: int) -> None:
    """
    Injects a small script into kanban.html that:
      1. Loads saved state from the server on page open.
      2. Auto-POSTs the board state to /api/data after every change.
    Safe to call repeatedly — patches only once.
    """
    if not os.path.exists(HTML_FILE):
        _log("INFO", f"{HTML_FILE} not found — skipping auto-save patch")
        return

    with open(HTML_FILE, "r", encoding="utf-8") as fh:
        html = fh.read()

    if PATCH_MARKER in html:
        _log("INFO", "kanban.html already patched — skipping")
        return

    snippet = f"""
<script>
{PATCH_MARKER}
(function () {{
  const API = 'http://localhost:{port}/api/data';
  const origRender = window.render;
  let debounceTimer;

  function autoSave() {{
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(async () => {{
      try {{
        await fetch(API, {{
          method:  'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body:    JSON.stringify(window.state)
        }});
      }} catch (_) {{ /* server offline — ignore */ }}
    }}, 800);
  }}

  // Wrap render so every board change triggers a save
  window.render = function (...args) {{
    if (origRender) origRender.apply(this, args);
    autoSave();
  }};

  // On page load, pull saved state from server
  fetch(API)
    .then(r => r.json())
    .then(d => {{
      if (d && Array.isArray(d.tasks) && d.tasks.length) {{
        window.state = d;
        if (origRender) origRender();
      }}
    }})
    .catch(() => {{ /* server offline — use default state */ }});
}})();
</script>
</body>"""

    html = html.replace("</body>", snippet)
    with open(HTML_FILE, "w", encoding="utf-8") as fh:
        fh.write(html)
    _log("INFO", f"kanban.html patched with auto-save on port {port}")


# ── Entry point ───────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Banking Project Kanban Board Server"
    )
    parser.add_argument("--port",     type=int, default=DEFAULT_PORT,
                        help=f"Port to listen on (default: {DEFAULT_PORT})")
    parser.add_argument("--data",     default=DEFAULT_DATA_FILE,
                        help=f"JSON data file path (default: {DEFAULT_DATA_FILE})")
    parser.add_argument("--no-patch", action="store_true",
                        help="Skip auto-save injection into kanban.html")
    args = parser.parse_args()

    # Create data file from template if it doesn't exist
    if not os.path.exists(args.data):
        save_data(args.data, dict(EMPTY_BOARD))
        _log("INFO", f"Created empty data file: {args.data}")

    # Patch HTML for auto-save
    if not args.no_patch:
        patch_html_autosave(args.port)

    server = KanbanServer(("", args.port), KanbanHandler, args.data)

    print()
    print("=" * 52)
    print("  🏦  Banking Project — Kanban Board Server")
    print("=" * 52)
    print(f"  URL       →  http://localhost:{args.port}")
    print(f"  Data file →  {os.path.abspath(args.data)}")
    print(f"  HTML file →  {os.path.abspath(HTML_FILE)}")
    print("  Press Ctrl+C to stop")
    print("=" * 52)
    print()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
        _log("INFO", "Server stopped.")
        sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\n[ERROR] {e}")
    finally:
        print("\nPress Enter to close...")
        input()
