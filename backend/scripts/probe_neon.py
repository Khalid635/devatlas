"""DB-backed probe against a RUNNING DevAtlas backend (default
http://localhost:8016). Health-only checks are not enough: this
registers a throwaway user, verifies the email code from the dev
outbox, logs in, calls /auth/me, creates/lists/archives a project,
then deletes the probe user from the DB. Exit 0 = all green.

Usage (from backend/, with the venv active):
    python scripts/probe_neon.py [--base-url http://localhost:8016]
"""
import argparse
import re
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))
load_dotenv(BACKEND_DIR.parent / ".env")

from app.db import SessionLocal  # noqa: E402
from app.models import User  # noqa: E402

OUTBOX = BACKEND_DIR / "dev_outbox.log"
ORIGIN = "http://localhost:5173"

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:8016")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")
    email = f"probe-{int(time.time())}@example.com"
    password = "probe-password-123"
    probe_user_id = None
    try:
        with httpx.Client(base_url=base, timeout=30.0) as c:
            r = c.get("/api/v1/health")
            ok = r.status_code == 200 and r.json().get("db") == "ok"
            check("health db ok", ok, f"alembic={r.json().get('alembic')}")
            if not ok:
                return 1
            csrf = c.get("/api/v1/auth/csrf").json()["csrf_token"]
            h = {"X-CSRF-Token": csrf, "Origin": ORIGIN}
            r = c.post("/api/v1/auth/register",
                       json={"email": email, "password": password}, headers=h)
            check("register 201", r.status_code == 201, r.text[:120])
            if r.status_code != 201:
                return 1
            code = None
            for ln in reversed(OUTBOX.read_text(encoding="utf-8").splitlines()):
                if email in ln:
                    m = re.findall(r"(\d{6})", ln)
                    if m:
                        code = m[-1]
                        break
            check("code in outbox", code is not None)
            if not code:
                return 1
            r = c.post("/api/v1/auth/verify-email",
                       json={"email": email, "code": code}, headers=h)
            check("verify-email 200", r.status_code == 200, r.text[:120])
            if r.status_code != 200:
                return 1
            # Verify rotates the CSRF token: use the new one from here on.
            h["X-CSRF-Token"] = r.json()["csrf_token"]
            r = c.post("/api/v1/auth/login",
                       json={"email": email, "password": password}, headers=h)
            check("login 200", r.status_code == 200, r.text[:120])
            if r.status_code != 200:
                return 1
            # Login also rotates the CSRF token.
            h["X-CSRF-Token"] = r.json()["csrf_token"]
            r = c.get("/api/v1/auth/me")
            check("me 200", r.status_code == 200
                  and r.json().get("email") == email)
            r = c.post("/api/v1/projects",
                       json={"name": "Probe Project",
                             "live_url": "https://example.com"},
                       headers=h)
            check("create project 201", r.status_code == 201, r.text[:120])
            if r.status_code != 201:
                return 1
            pid = r.json()["id"]
            check("project starts unverified",
                  r.json()["verified"] is False)
            r = c.get("/api/v1/projects")
            check("list contains project",
                  any(p["id"] == pid for p in r.json()))
            r = c.post(f"/api/v1/projects/{pid}/archive", headers=h)
            check("archive 200", r.status_code == 200
                  and r.json()["archived"] is True)
            r = c.post("/api/v1/auth/logout", headers=h)
            check("logout 200", r.status_code == 200)
            r = c.get("/api/v1/auth/me")
            check("me 401 after logout", r.status_code == 401)
    finally:
        with SessionLocal() as db:
            row = db.query(User).filter_by(email=email).first()
            if row is not None:
                probe_user_id = row.id
                db.delete(row)
                db.commit()
        check("probe user cleaned up", probe_user_id is not None,
              f"id={probe_user_id}")
    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
