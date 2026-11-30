import http.server
import json
import os
import re
import socketserver
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = 8765
_GL_CACHE = {}
_GL_LOCK = threading.Lock()
GL_TTL = 300


class DashboardHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def _send_json(self, code, payload_bytes):
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload_bytes)))
        self.end_headers()
        self.wfile.write(payload_bytes)

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path.startswith("/api/gamelog/"):
            pid = parsed.path[len("/api/gamelog/"):].strip("/")
            qs = urllib.parse.parse_qs(parsed.query)
            season = (qs.get("season") or [""])[0]
            nocache = (qs.get("nocache") or [""])[0] == "1"
            if not re.fullmatch(r"\d{1,10}", pid) or (season and not re.fullmatch(r"202\d", season)):
                self._send_json(400, json.dumps({"error": "invalid parameter"}).encode("utf-8"))
                return
            key = (pid, season)
            now = time.time()
            if not nocache:
                with _GL_LOCK:
                    hit = _GL_CACHE.get(key)
                    if hit and (now - hit[0]) < GL_TTL:
                        self._send_json(200, hit[1])
                        return
            url = f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{pid}/gamelog"
            if season:
                url += f"?season={season}"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=12) as resp:
                    raw = resp.read()
                with _GL_LOCK:
                    _GL_CACHE[key] = (time.time(), raw)
                self._send_json(200, raw)
            except Exception as e:
                self._send_json(502, json.dumps({"error": str(e)}).encode("utf-8"))
            return
        super().do_GET()

    def do_POST(self):
        if self.path != "/api/refresh":
            self.send_error(404)
            return
        try:
            subprocess.run(
                [sys.executable, os.path.join(ROOT, "refresh_dashboard.py"), "--fetch"],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            data_js_path = os.path.join(ROOT, "dashboard_data.js")
            if os.path.exists(data_js_path):
                with open(data_js_path) as f:
                    js_txt = f.read().strip()
                m = re.match(r"^(?:const|let)\s+DATA\s*=\s*(\{.*\});?$", js_txt, re.S)
                payload = m.group(1).encode("utf-8") if m else b"{}"
            else:
                with open(os.path.join(ROOT, "fantasy_dashboard.html")) as f:
                    html = f.read()
                m = re.search(r"(?:const|let) DATA = (\{.*?\});\n", html)
                payload = m.group(1).encode("utf-8") if m else b"{}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except Exception as e:
            err = json.dumps({"error": str(e)}).encode("utf-8")
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(err)))
            self.end_headers()
            self.wfile.write(err)


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    url = f"http://127.0.0.1:{PORT}/fantasy_dashboard.html"
    print(f"Serving Fantasy Dashboard at {url}")
    print("Press Ctrl+C to stop.")
    threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    with ThreadingServer(("127.0.0.1", PORT), DashboardHandler) as srv:
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")

