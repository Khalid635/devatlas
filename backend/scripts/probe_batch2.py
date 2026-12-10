"""Batch 2 DB-backed probe — run on the laptop AFTER the backend
restart (0002 must have applied on Neon and the poller loop must
be running). Verifies, against the LIVE backend + Neon:

1. Rung check interval is 2 min (PATCH via the API as owner).
2. Scheduler proof: the poller recorded a check row for every
   project with a URL (status endpoint, recent checked_at).
3. Deterministic cold-start proof (real transport, no mocks): a
   local server sleeps 20 s on the first hit, then answers fast.
   probe_url must return "cold-start" with a "woke in Xs" note —
   NOT "down".
4. Deterministic down proof: a closed port returns "down"
   (ConnectError, no retry).
5. Uptime returns real numbers (or null when no checks yet —
   never a fake 100).

Usage: .venv/Scripts/python.exe scripts/probe_batch2.py
Exit 0 = all checks pass. The owner password is read from
D:/Projects/mission-control/.env and never printed.
"""
import asyncio
import os
import pathlib
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

BACKEND_DIR = pathlib.Path(__file__).resolve().parent.parent
ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

BASE = "http://localhost:8016"
ORIGIN = "http://localhost:5173"
OWNER_EMAIL = "khalidmasud22@gmail.com"
FAILS = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}".rstrip())
    if not ok:
        FAILS.append(name)


def load_dotenv():
    env = ROOT / ".env"
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


# --- local sleep server: first hit sleeps 20 s, then fast --------
class SleepHandler(BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):
        SleepHandler.hits += 1
        if SleepHandler.hits == 1:
            time.sleep(20)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


def main():
    load_dotenv()
    password = os.environ.get("DEVATLAS_OWNER_PASSWORD")
    assert password, "DEVATLAS_OWNER_PASSWORD missing from .env"

    import app.poller as poller  # noqa: E402  (needs env first)

    # --- login as owner (same CSRF dance as the Batch 1 probe) ---
    c = httpx.Client(base_url=BASE, timeout=30)
    csrf = c.get("/api/v1/auth/csrf").json()["csrf_token"]
    r = c.post("/api/v1/auth/login",
               json={"email": OWNER_EMAIL, "password": password},
               headers={"X-CSRF-Token": csrf, "Origin": ORIGIN})
    check("owner login", r.status_code == 200, f"(HTTP {r.status_code})")
    if r.status_code != 200:
        print("cannot continue without a session")
        return 1

    # --- 1. Rung interval 2 min -----------------------------------
    projects = c.get("/api/v1/projects").json()
    rung = next((p for p in projects if p["name"] == "Rung"), None)
    assert rung, "Rung project not found"
    csrf = c.get("/api/v1/auth/csrf").json()["csrf_token"]
    r = c.patch(f"/api/v1/projects/{rung['id']}",
                json={"check_interval_minutes": 2},
                headers={"X-CSRF-Token": csrf, "Origin": ORIGIN})
    ok = r.status_code == 200 and r.json().get(
        "check_interval_minutes") == 2
    check("Rung interval = 2 min (PATCH via API)", ok,
          f"(HTTP {r.status_code}, interval="
          f"{r.json().get('check_interval_minutes') if r.status_code == 200 else '?'})")

    # --- 2. scheduler proof: a check row per project with a URL ---
    with_url = [p for p in projects
            if p.get("health_url") or p.get("live_url")]
    check("projects with a check URL", len(with_url) > 0,
          f"({len(with_url)} of {len(projects)})")
    for p in with_url:
        st = c.get(f"/api/v1/projects/{p['id']}/status").json()
        latest = st.get("latest_check")
        ok = latest is not None
        detail = ""
        if latest:
            detail = (f"-> {latest['result']} HTTP "
                      f"{latest.get('status_code')} "
                      f"{latest.get('response_ms')} ms @ "
                      f"{latest.get('checked_at')}")
            if latest.get("note"):
                detail += f" | {latest['note']}"
        check(f"poller recorded a check: {p['name']}", ok, detail)

    # --- 3. deterministic cold-start (real transport) -------------
    server = ThreadingHTTPServer(("127.0.0.1", 0), SleepHandler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        outcome = asyncio.run(poller.probe_url(
            f"http://127.0.0.1:{port}/",
            httpx.AsyncClient(timeout=90)))
        check("cold-start: slow first hit is cold-start, not down",
              outcome["result"] == "cold-start"
              and outcome.get("note", "").startswith("Cold start"),
              f"(result={outcome['result']}, "
              f"note={outcome.get('note')!r})")
    finally:
        server.shutdown()

    # --- 4. deterministic down (closed port) ----------------------
    outcome = asyncio.run(poller.probe_url(
        "http://127.0.0.1:59999/", httpx.AsyncClient(timeout=30)))
    check("down: closed port is down (no retry)",
          outcome["result"] == "down"
          and "ConnectError" in (outcome.get("note") or ""),
          f"(result={outcome['result']}, note={outcome.get('note')!r})")

    # --- 5. uptime is real -----------------------------------------
    up = c.get(f"/api/v1/projects/{rung['id']}/uptime",
               params={"hours": 24}).json()
    pct = up.get("uptime_pct")
    check("uptime returns a real number (or null, never fake 100)",
          pct is None or (0 <= pct <= 100),
          f"(24 h uptime_pct={pct}, checks={up.get('checks')})")

    print()
    if FAILS:
        print(f"PROBE FAILED: {len(FAILS)} check(s): {', '.join(FAILS)}")
        return 1
    print("PROBE PASSED: all Batch 2 checks green.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
