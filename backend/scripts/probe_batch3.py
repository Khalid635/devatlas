"""Batch 3 live probe — run on the laptop AFTER the backend restart.

Verifies, against the LIVE backend + Neon, that the overview
endpoint returns real poller data (never mocked):
1. Overview returns every non-archived project + summary counts
   that add up and match a recomputation from the items.
2. Each item's latest_check / uptime_24h matches the per-project
   /status and /uptime endpoints exactly (same rows, no drift).
3. The 3 Unverified projects (Expense Tracker, Movie Collection,
   ZARA) report latest_check None and uptime_pct None — never a
   fake number.

Usage: .venv/Scripts/python.exe scripts/probe_batch3.py
Exit 0 = all checks pass. The owner password is read from
D:/Projects/mission-control/.env and never printed.
"""
import os
import pathlib
import sys

import httpx

BACKEND_DIR = pathlib.Path(__file__).resolve().parent.parent
ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

BASE = "http://localhost:8016"
ORIGIN = "http://localhost:5173"
OWNER_EMAIL = "khalidmasud22@gmail.com"
UNVERIFIED = {"Expense Tracker API", "Movie Collection API", "ZARA"}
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


def main():
    load_dotenv()
    password = os.environ.get("DEVATLAS_OWNER_PASSWORD", "")
    assert password, "DEVATLAS_OWNER_PASSWORD missing from .env"

    c = httpx.Client(base_url=BASE, timeout=30)
    csrf = c.get("/api/v1/auth/csrf").json()["csrf_token"]
    r = c.post("/api/v1/auth/login",
               json={"email": OWNER_EMAIL, "password": password},
               headers={"X-CSRF-Token": csrf, "Origin": ORIGIN})
    check("owner login", r.status_code == 200, f"(HTTP {r.status_code})")
    if r.status_code != 200:
        print("cannot continue without a session")
        return 1

    # --- 1. overview shape + summary adds up ----------------------
    r = c.get("/api/v1/projects/overview")
    check("overview returns 200", r.status_code == 200,
          f"(HTTP {r.status_code})")
    if r.status_code != 200:
        print(r.text[:500])
        return 1
    data = r.json()
    items = data["projects"]
    summary = data["summary"]
    listed = c.get("/api/v1/projects").json()
    check("overview lists every project",
          len(items) == len(listed) == summary["total"],
          f"(overview={len(items)}, list={len(listed)}, "
          f"total={summary['total']})")
    buckets = {"live": 0, "warning": 0, "down": 0, "unverified": 0}
    for item in items:
        latest = item["latest_check"]
        if latest is None:
            buckets["unverified"] += 1
        elif latest["result"] == "up":
            buckets["live"] += 1
        elif latest["result"] in ("slow", "cold-start"):
            buckets["warning"] += 1
        elif latest["result"] == "down":
            buckets["down"] += 1
        else:
            buckets["unverified"] += 1
    check("summary buckets match the items",
          all(summary[k] == v for k, v in buckets.items()),
          f"(summary={summary}, recomputed={buckets})")

    # --- 2. each item matches the per-project endpoints ------------
    for item in items:
        pid = item["project"]["id"]
        name = item["project"]["name"]
        st = c.get(f"/api/v1/projects/{pid}/status").json()
        up = c.get(f"/api/v1/projects/{pid}/uptime",
                   params={"hours": 24}).json()
        latest = item["latest_check"]
        st_latest = st.get("latest_check")
        same_check = (
            (latest is None and st_latest is None)
            or (latest is not None and st_latest is not None
                and latest["id"] == st_latest["id"]))
        same_uptime = (
            item["uptime_24h"]["uptime_pct"] == up["uptime_pct"]
            and item["uptime_24h"]["checks"] == up["checks"])
        result = latest["result"] if latest else "no check"
        ms = latest["response_ms"] if latest else None
        pct = item["uptime_24h"]["uptime_pct"]
        check(f"overview matches live status: {name}",
              same_check and same_uptime,
              f"(-> {result} {ms} ms, uptime {pct}%)")
        if name in UNVERIFIED:
            check(f"Unverified stays honest: {name}",
                  latest is None and pct is None,
                  "(no check row, uptime null)")

    # --- 3. print the table ---------------------------------------
    print("\nOverview (live):")
    for item in items:
        latest = item["latest_check"]
        name = item["project"]["name"]
        if latest:
            print(f"  {name}: {latest['result']} "
                  f"{latest.get('response_ms')} ms, "
                  f"uptime {item['uptime_24h']['uptime_pct']}%, "
                  f"checked {latest['checked_at']}")
        else:
            print(f"  {name}: no check yet (Unverified)")
    print(f"Summary: {summary}")

    print(f"\n{'PROBE PASSED' if not FAILS else 'PROBE FAILED'} "
          f"({len(FAILS)} failures)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
