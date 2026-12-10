"""Seeds projects from seed_projects.local.json (your real inventory,
if present) or the generic seed_projects.json example.

Creates each project through the API as the owner (so validation and
ownership run for real), then sets verified/verified_note directly
in the DB — the API never accepts `verified` from a client, by
design. Safe to re-run: existing projects (matched by slug) are
skipped.

Set DEVATLAS_OWNER_EMAIL in .env (the owner account email).
Usage (from backend/, with the venv active, after seed_owner.py):
    python scripts/seed_projects.py [--base-url http://localhost:8016]
"""
import argparse
import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))
ENV_PATH = BACKEND_DIR.parent / ".env"
load_dotenv(ENV_PATH)

from app.db import SessionLocal  # noqa: E402
from app.models import Project  # noqa: E402

ORIGIN = "http://localhost:5173"
OWNER_EMAIL = os.environ.get("DEVATLAS_OWNER_EMAIL", "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:8016")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")
    password = os.environ.get("DEVATLAS_OWNER_PASSWORD")
    if not password:
        print("DEVATLAS_OWNER_PASSWORD is not in .env — run seed_owner.py first")
        return 1
    seed_file = BACKEND_DIR / "scripts" / "seed_projects.local.json"
    if not seed_file.exists():
        seed_file = BACKEND_DIR / "scripts" / "seed_projects.json"
    items = json.loads(seed_file.read_text(encoding="utf-8"))
    with httpx.Client(base_url=base, timeout=30.0) as c:
        csrf = c.get("/api/v1/auth/csrf").json()["csrf_token"]
        h = {"X-CSRF-Token": csrf, "Origin": ORIGIN}
        r = c.post("/api/v1/auth/login",
                   json={"email": OWNER_EMAIL, "password": password}, headers=h)
        if r.status_code != 200:
            print(f"owner login failed: {r.status_code} {r.text[:200]}")
            return 1
        # Login rotates the CSRF token: use the new one from here on.
        h["X-CSRF-Token"] = r.json()["csrf_token"]
        existing = {p["slug"] for p in c.get("/api/v1/projects").json()}
        created, skipped = 0, 0
        for item in items:
            slug = item["name"].lower().replace(" ", "-")
            if slug in existing:
                print(f"skip (exists): {item['name']}")
                skipped += 1
                continue
            body = {k: item[k] for k in (
                "name", "description", "type", "live_url", "health_url",
                "repo_url", "host", "check_interval_minutes", "tier")}
            r = c.post("/api/v1/projects", json=body, headers=h)
            if r.status_code != 201:
                print(f"FAILED {item['name']}: {r.status_code} {r.text[:200]}")
                return 1
            print(f"created: {item['name']} (id={r.json()['id']})")
            created += 1
    # verified / verified_note / local_only are server-determined:
    # set them in the DB. Re-running updates existing rows too, so
    # flipping a project local-only in the JSON applies on re-seed.
    with SessionLocal() as db:
        for item in items:
            slug = item["name"].lower().replace(" ", "-")
            row = db.query(Project).filter_by(slug=slug).first()
            if row is None:
                print(f"WARNING: no DB row for {item['name']}")
                continue
            row.verified = bool(item["verified"])
            row.verified_note = item["verified_note"]
            row.local_only = bool(item.get("local_only", False))
        db.commit()
    print(f"done: {created} created, {skipped} skipped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
