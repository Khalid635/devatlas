#!/usr/bin/env python3
"""DevAtlas local agent — Batch 7.

Runs on the owner's laptop and reports localhost service health
to the DevAtlas backend. The laptop sits behind CGNAT (no public
IP), so the backend cannot probe these services itself — this
agent pushes reports instead.

Design rules:
- Python standard library ONLY (no pip installs, ever).
- Probe facts, not verdicts: the agent reports reachable/status/
  ms and the backend classifies (one source of truth for "slow").
- Never crash-loops: a failed report backs off and retries; a
  failed probe is data ("down"), not an exception.
- The token is read from the config file (or the
  DEVATLAS_AGENT_TOKEN env var) and is never printed or logged.

Usage:
    py -X utf8 devatlas_agent.py [--config devatlas-agent.json]
    py -X utf8 devatlas_agent.py --once      # one cycle, then exit

Config (JSON, see devatlas-agent.example.json):
    backend_url   e.g. "http://127.0.0.1:8016"
    token         the one-time token from DevAtlas Settings
    interval_s    seconds between reports (default 60)
    services[]    {slug, kind: http|tcp, host, port, path,
                   timeout_s}
"""
import argparse
import json
import os
import platform
import shutil
import socket
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

AGENT_VERSION = "1.0.0"
DEFAULT_INTERVAL_S = 60
MAX_BACKOFF_S = 300


def log(msg: str) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {msg}", flush=True)


# --------------------------------------------------------------------- #
# Probes — facts only; the backend classifies.                           #
# --------------------------------------------------------------------- #

def _human_error(exc: Exception) -> str:
    """Probe failures land in Activity/incident text — keep them
    readable, never raw OS/Python strings."""
    reason = getattr(exc, "reason", exc)  # unwrap URLError
    if isinstance(reason, ConnectionRefusedError):
        return "connection refused — nothing listening on that port"
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return "timed out — no answer within the probe timeout"
    if isinstance(reason, socket.gaierror):
        return "host not found"
    if isinstance(reason, ConnectionResetError):
        return "connection reset by the service"
    text = str(reason).strip()
    return (text[:160] if text else type(exc).__name__)


def probe_http(service: dict) -> dict:
    host = service.get("host", "127.0.0.1")
    port = int(service["port"])
    path = service.get("path", "/")
    timeout = float(service.get("timeout_s", 5))
    url = f"http://{host}:{port}{path}"
    started = time.monotonic()
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": f"DevAtlas-Agent/{AGENT_VERSION}"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ms = int((time.monotonic() - started) * 1000)
            return {"slug": service["slug"], "reachable": True,
                    "status_code": resp.status, "response_ms": ms,
                    "note": None}
    except urllib.error.HTTPError as exc:
        # The service answered with an error status — still a fact.
        ms = int((time.monotonic() - started) * 1000)
        return {"slug": service["slug"], "reachable": True,
                "status_code": exc.code, "response_ms": ms,
                "note": None}
    except Exception as exc:  # noqa: BLE001 — probe failure is data
        return {"slug": service["slug"], "reachable": False,
                "status_code": None, "response_ms": None,
                "note": _human_error(exc)}


def probe_tcp(service: dict) -> dict:
    host = service.get("host", "127.0.0.1")
    port = int(service["port"])
    timeout = float(service.get("timeout_s", 5))
    started = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            ms = int((time.monotonic() - started) * 1000)
            return {"slug": service["slug"], "reachable": True,
                    "status_code": None, "response_ms": ms,
                    "note": None}
    except Exception as exc:  # noqa: BLE001 — probe failure is data
        return {"slug": service["slug"], "reachable": False,
                "status_code": None, "response_ms": None,
                "note": _human_error(exc)}


def probe(service: dict) -> dict:
    if service.get("kind", "http") == "tcp":
        return probe_tcp(service)
    return probe_http(service)


# --------------------------------------------------------------------- #
# Host stats — best effort, every field may be None.                     #
# --------------------------------------------------------------------- #

def _disk_stats() -> dict:
    try:
        root = "C:\\" if platform.system() == "Windows" else "/"
        usage = shutil.disk_usage(root)
        return {"disk_total_gb": round(usage.total / 1e9, 1),
                "disk_free_gb": round(usage.free / 1e9, 1)}
    except Exception:
        return {}


def _memory_pct() -> float | None:
    try:
        if platform.system() == "Windows":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual",
                             ctypes.c_ulonglong)]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(
                    ctypes.byref(stat)):
                return float(stat.dwMemoryLoad)
            return None
        with open("/proc/meminfo", encoding="utf-8") as fh:
            fields = {}
            for line in fh:
                parts = line.split(":")
                if len(parts) == 2:
                    fields[parts[0]] = int(parts[1].split()[0])
        total = fields.get("MemTotal", 0)
        avail = fields.get("MemAvailable", 0)
        if total:
            return round(100.0 * (total - avail) / total, 1)
    except Exception:
        pass
    return None


def _uptime_s() -> int | None:
    try:
        if platform.system() == "Windows":
            import ctypes
            return int(ctypes.windll.kernel32.GetTickCount64() / 1000)
        with open("/proc/uptime", encoding="utf-8") as fh:
            return int(float(fh.read().split()[0]))
    except Exception:
        return None


def host_stats() -> dict:
    stats = {
        "os": f"{platform.system()} {platform.release()}".strip(),
        "mem_used_pct": _memory_pct(),
        "uptime_s": _uptime_s(),
        "cpu_count": os.cpu_count(),
    }
    stats.update(_disk_stats())
    return {k: v for k, v in stats.items() if v is not None}


# --------------------------------------------------------------------- #
# Reporting                                                              #
# --------------------------------------------------------------------- #

def send_report(backend_url: str, token: str, payload: dict,
                timeout: float = 15.0) -> dict:
    url = backend_url.rstrip("/") + "/api/v1/agent/report"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {token}",
                 "User-Agent": f"DevAtlas-Agent/{AGENT_VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_cycle(config: dict) -> bool:
    """Probe everything, send one report. True on HTTP success."""
    results = [probe(s) for s in config.get("services", [])]
    payload = {
        "agent_version": AGENT_VERSION,
        "hostname": platform.node(),
        "host": host_stats(),
        "services": results,
    }
    try:
        reply = send_report(config["backend_url"], config["token"],
                            payload)
    except Exception as exc:  # noqa: BLE001 — retry next cycle
        log(f"report failed: {type(exc).__name__}: {exc}")
        return False
    rejected = reply.get("rejected") or []
    summary = ", ".join(
        f"{r['slug']}={'up' if r['reachable'] else 'DOWN'}"
        for r in results)
    log(f"reported {reply.get('accepted', 0)} service(s): {summary}")
    if rejected:
        log(f"backend rejected unknown slug(s): {rejected} — "
            "check the service list in DevAtlas Settings")
    return True


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        config = json.load(fh)
    token = os.environ.get("DEVATLAS_AGENT_TOKEN") or config.get("token")
    if not token:
        raise SystemExit(
            "No token: set DEVATLAS_AGENT_TOKEN or add \"token\" to "
            f"{path} (create the agent in DevAtlas Settings first).")
    config["token"] = token
    if not config.get("backend_url"):
        raise SystemExit("Config needs backend_url, e.g. "
                         "\"http://127.0.0.1:8016\".")
    return config


def main() -> int:
    parser = argparse.ArgumentParser(description="DevAtlas local agent")
    parser.add_argument("--config", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "devatlas-agent.json"))
    parser.add_argument("--once", action="store_true",
                        help="run one probe+report cycle and exit")
    args = parser.parse_args()

    config = load_config(args.config)
    interval = int(config.get("interval_s", DEFAULT_INTERVAL_S))
    log(f"DevAtlas local agent {AGENT_VERSION} — "
        f"{len(config.get('services', []))} service(s), "
        f"every {interval}s -> {config['backend_url']}")

    if args.once:
        return 0 if run_cycle(config) else 1

    backoff = interval
    while True:
        ok = run_cycle(config)
        if ok:
            backoff = interval
            time.sleep(interval)
        else:
            # Backend unreachable (restarting, laptop just woke…):
            # wait longer each time, capped — never a crash loop.
            log(f"retrying in {backoff}s")
            time.sleep(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF_S)


if __name__ == "__main__":
    sys.exit(main())
