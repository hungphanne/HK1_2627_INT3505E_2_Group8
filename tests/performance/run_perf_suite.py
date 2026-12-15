"""Reproducible performance test suite runner for HotelGenie TV3."""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[2]
LOCUSTFILE = ROOT / "tests" / "performance" / "locustfile.py"
CONFLICT_PROBE = ROOT / "tests" / "performance" / "verify_conflict_probe.py"


@dataclass(frozen=True)
class TierSpec:
    name: str
    users: int
    spawn_rate: int
    run_time: str
    day_offset: int
    warmup_only: bool = False
    capture_docker_stats: bool = True


FULL_TIERS = (
    TierSpec("warmup", users=10, spawn_rate=5, run_time="20s", day_offset=30, warmup_only=True, capture_docker_stats=False),
    TierSpec("smoke", users=5, spawn_rate=5, run_time="30s", day_offset=100, capture_docker_stats=False),
    TierSpec("tier_10u_60s", users=10, spawn_rate=5, run_time="60s", day_offset=200),
    TierSpec("tier_50u_120s_run1", users=50, spawn_rate=10, run_time="120s", day_offset=400),
    TierSpec("tier_50u_120s_run2", users=50, spawn_rate=10, run_time="120s", day_offset=800),
    TierSpec("tier_100u_120s", users=100, spawn_rate=20, run_time="120s", day_offset=1200),
)

SMOKE_TIERS = (
    TierSpec("smoke", users=5, spawn_rate=5, run_time="30s", day_offset=100, capture_docker_stats=False),
)

LIVE_DEMO_TIERS = (
    TierSpec("live_demo_10u_30s", users=10, spawn_rate=2, run_time="30s", day_offset=1600, capture_docker_stats=False),
)


def _find_locust_bin(explicit: str | None) -> str:
    if explicit:
        return explicit
    venv_locust = ROOT / ".venv" / "Scripts" / "locust.exe"
    if venv_locust.is_file():
        return str(venv_locust)
    venv_locust_posix = ROOT / ".venv" / "bin" / "locust"
    if venv_locust_posix.is_file():
        return str(venv_locust_posix)
    which_locust = shutil.which("locust")
    if which_locust:
        return which_locust
    raise FileNotFoundError("Could not find locust binary in .venv/Scripts/locust.exe or PATH")


def _find_python_for_locust(locust_bin: str) -> str | None:
    locust_path = Path(locust_bin)
    for candidate_name in ("python.exe", "python3", "python"):
        candidate = locust_path.parent / candidate_name
        if candidate.is_file():
            return str(candidate)
    return None


def _verify_timezone_environment(locust_bin: str | None = None) -> None:
    try:
        ZoneInfo("Asia/Ho_Chi_Minh")
    except ZoneInfoNotFoundError as err:
        raise RuntimeError(
            "Timezone 'Asia/Ho_Chi_Minh' is unavailable in the runner Python (missing tzdata). "
            "Install dependencies with: pip install -r tests/performance/requirements.txt"
        ) from err

    if locust_bin:
        locust_python = _find_python_for_locust(locust_bin)
        if locust_python and Path(locust_python).resolve() != Path(sys.executable).resolve():
            probe = subprocess.run(
                [locust_python, "-c", "from zoneinfo import ZoneInfo; ZoneInfo('Asia/Ho_Chi_Minh')"],
                capture_output=True,
                text=True,
                check=False,
            )
            if probe.returncode != 0:
                raise RuntimeError(
                    f"Timezone 'Asia/Ho_Chi_Minh' is unavailable in Locust Python ({locust_python}). "
                    "Install dependencies with: pip install -r tests/performance/requirements.txt"
                )


def _preflight(host: str, locust_bin: str | None = None) -> None:
    _verify_timezone_environment(locust_bin)
    base = host.rstrip("/")
    for path in ("/healthz", "/api/v1/hotels"):
        try:
            with urlopen(f"{base}{path}", timeout=5) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"Preflight {path} returned HTTP {resp.status}")
        except URLError as err:
            raise RuntimeError(f"Preflight {path} failed: {err}") from err


def _parse_seconds(duration: str) -> int:
    if duration.endswith("s"):
        return int(duration[:-1])
    if duration.endswith("m"):
        return int(duration[:-1]) * 60
    return int(duration)


def _capture_docker_stats(project: str, out_file: Path) -> None:
    ps = subprocess.run(
        ["docker", "ps", "--filter", f"label=com.docker.compose.project={project}", "--format", "{{.Names}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    names = [line.strip() for line in ps.stdout.splitlines() if line.strip()]
    if not names:
        return
    stats = subprocess.run(
        ["docker", "stats", "--no-stream", "--format", "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.NetIO}}\t{{.PIDs}}", *names],
        capture_output=True,
        text=True,
        check=False,
    )
    out_file.write_text(stats.stdout + stats.stderr, encoding="utf-8")


def _parse_stats_csv(csv_path: Path) -> tuple[dict, list[dict]]:
    if not csv_path.is_file():
        return {}, []
    endpoints: list[dict] = []
    aggregated: dict = {}
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            reqs = int(row["Request Count"])
            fails = int(row["Failure Count"])
            entry = {
                "type": row["Type"],
                "name": row["Name"],
                "requests": reqs,
                "failures": fails,
                "error_rate_pct": round((fails / reqs * 100.0) if reqs else 0.0, 2),
                "median_ms": float(row["Median Response Time"]),
                "avg_ms": round(float(row["Average Response Time"]), 2),
                "min_ms": float(row["Min Response Time"]),
                "max_ms": float(row["Max Response Time"]),
                "rps": round(float(row["Requests/s"]), 2),
                "failures_per_s": round(float(row["Failures/s"]), 2),
                "p50_ms": float(row["50%"]),
                "p95_ms": float(row["95%"]),
                "p99_ms": float(row["99%"]),
            }
            if row["Name"] == "Aggregated":
                aggregated = entry
            else:
                endpoints.append(entry)
    return aggregated, endpoints


def _parse_exceptions_csv(csv_path: Path) -> tuple[int, list[dict]]:
    if not csv_path.is_file():
        return 0, []
    entries: list[dict] = []
    total = 0
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            raw_count = (row.get("Count") or "0").strip()
            count = int(raw_count) if raw_count else 0
            total += count
            entries.append({
                "count": count,
                "message": (row.get("Message") or "").strip(),
                "nodes": (row.get("Nodes") or "").strip(),
            })
    return total, entries


def _evaluate_acceptance(mode: str, results: list[dict], conflict_probe_ok: bool | None) -> dict:
    total_exceptions = sum(int(t.get("exceptions_count", 0)) for t in results)
    exceptions_zero = total_exceptions == 0

    if mode in ("smoke", "live-demo"):
        target_tiers = results
    else:
        target_tiers = [t for t in results if t.get("name") == "smoke"]

    smoke_zero_failures = bool(target_tiers) and all(
        int(t.get("aggregated", {}).get("requests", 0)) > 0
        and int(t.get("aggregated", {}).get("failures", 0)) == 0
        for t in target_tiers
    )
    passed = exceptions_zero and smoke_zero_failures
    if conflict_probe_ok is not None:
        passed = passed and conflict_probe_ok

    return {
        "exceptions_zero": exceptions_zero,
        "total_exceptions": total_exceptions,
        "smoke_zero_failures": smoke_zero_failures,
        "conflict_probe_passed": conflict_probe_ok,
        "passed": passed,
    }


def _run_tier(locust_bin: str, host: str, project: str, out_dir: Path, tier: TierSpec, catalog_mode: str) -> dict:
    prefix = out_dir / tier.name
    raw_txt = out_dir / f"{tier.name}.txt"
    html_path = out_dir / f"{tier.name}.html"
    breakdown_path = out_dir / f"{tier.name}_breakdown.json"
    docker_stats_path = out_dir / f"docker_stats_{tier.name}.txt"

    cmd = [
        locust_bin,
        "-f", str(LOCUSTFILE),
        "--headless",
        "--host", host,
        "--users", str(tier.users),
        "--spawn-rate", str(tier.spawn_rate),
        "--run-time", tier.run_time,
        "--csv", str(prefix),
        "--csv-full-history",
        "--html", str(html_path),
        "--exit-code-on-error", "0",
        "--only-summary",
    ]
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PERF_DAY_OFFSET"] = str(tier.day_offset)
    env["PERF_BREAKDOWN_PATH"] = str(breakdown_path)
    env["PERF_CATALOG_MODE"] = catalog_mode

    print(
        f"\n=== Running {tier.name}: users={tier.users}, spawn={tier.spawn_rate}/s, "
        f"run_time={tier.run_time}, catalog={catalog_mode} ===",
        flush=True,
    )
    started_at = datetime.now(timezone.utc).isoformat()
    with raw_txt.open("w", encoding="utf-8", errors="replace") as log_file:
        proc = subprocess.Popen(
            cmd,
            cwd=ROOT,
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )

        stats_captured = False
        midpoint_s = max(5, _parse_seconds(tier.run_time) // 2)
        t0 = time.monotonic()
        while proc.poll() is None:
            if tier.capture_docker_stats and not stats_captured and (time.monotonic() - t0) >= midpoint_s:
                _capture_docker_stats(project, docker_stats_path)
                stats_captured = True
            time.sleep(1.0)

        proc.wait()
    if tier.capture_docker_stats and not stats_captured:
        _capture_docker_stats(project, docker_stats_path)

    stats_csv = out_dir / f"{tier.name}_stats.csv"
    exceptions_csv = out_dir / f"{tier.name}_exceptions.csv"
    aggregated, endpoints = _parse_stats_csv(stats_csv)
    exceptions_count, exceptions = _parse_exceptions_csv(exceptions_csv)
    breakdown = json.loads(breakdown_path.read_text(encoding="utf-8")) if breakdown_path.is_file() else {}

    print(
        f"Completed {tier.name} (exit={proc.returncode}): "
        f"reqs={aggregated.get('requests', 0)}, fails={aggregated.get('failures', 0)}, "
        f"exceptions={exceptions_count}, err={aggregated.get('error_rate_pct', 0)}%, "
        f"rps={aggregated.get('rps', 0)}, p50={aggregated.get('p50_ms', 0)}ms, "
        f"p95={aggregated.get('p95_ms', 0)}ms",
        flush=True,
    )
    return {
        "name": tier.name,
        "warmup_only": tier.warmup_only,
        "users": tier.users,
        "spawn_rate": tier.spawn_rate,
        "run_time": tier.run_time,
        "day_offset": tier.day_offset,
        "catalog_mode": catalog_mode,
        "started_at_utc": started_at,
        "locust_exit_code": proc.returncode,
        "aggregated": aggregated,
        "endpoints": endpoints,
        "exceptions_count": exceptions_count,
        "exceptions": exceptions,
        "category_totals": breakdown.get("category_totals", {}),
        "breakdown": breakdown.get("breakdown", []),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run HotelGenie TV3 Locust benchmark suite.")
    parser.add_argument("--host", default="http://127.0.0.1:18088")
    parser.add_argument("--project", default="hotelgenie-w15-perf")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "docs" / "week15" / "evidence" / "performance")
    parser.add_argument("--locust-bin", default=None)
    parser.add_argument("--mode", choices=("full", "smoke", "live-demo"), default="full")
    parser.add_argument("--catalog-mode", choices=("auto", "seed"), default="auto")
    parser.add_argument("--cooldown-seconds", type=int, default=10)
    args = parser.parse_args()

    locust_bin = _find_locust_bin(args.locust_bin)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    _preflight(args.host, locust_bin)

    tiers = {"full": FULL_TIERS, "smoke": SMOKE_TIERS, "live-demo": LIVE_DEMO_TIERS}[args.mode]
    results = []
    for idx, tier in enumerate(tiers):
        if idx > 0 and args.cooldown_seconds > 0:
            print(f"Cooling down {args.cooldown_seconds}s before next tier...", flush=True)
            time.sleep(args.cooldown_seconds)
        results.append(_run_tier(locust_bin, args.host, args.project, args.output_dir, tier, args.catalog_mode))

    conflict_summary = None
    conflict_probe_ok: bool | None = None
    if args.mode == "full":
        probe_json = args.output_dir / "conflict_probe.json"
        probe_txt = args.output_dir / "conflict_probe.txt"
        probe_proc = subprocess.run(
            [
                sys.executable, "-B", str(CONFLICT_PROBE),
                "--host", args.host,
                "--threads", "10",
                "--day-offset", "2500",
                "--catalog-mode", args.catalog_mode,
                "--json-out", str(probe_json),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        probe_txt.write_text(probe_proc.stdout + probe_proc.stderr, encoding="utf-8")
        conflict_probe_ok = probe_proc.returncode == 0
        if probe_json.is_file():
            conflict_summary = json.loads(probe_json.read_text(encoding="utf-8"))

    acceptance = _evaluate_acceptance(args.mode, results, conflict_probe_ok)
    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "host": args.host,
        "mode": args.mode,
        "catalog_mode": args.catalog_mode,
        "tiers": results,
        "conflict_probe": conflict_summary,
        "acceptance": acceptance,
    }
    summary_path = args.output_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nSaved summary to {summary_path}", flush=True)
    if not acceptance["passed"]:
        print(
            f"ACCEPTANCE FAILED: total_exceptions={acceptance['total_exceptions']}, "
            f"smoke_zero_failures={acceptance['smoke_zero_failures']}, "
            f"conflict_probe_passed={acceptance['conflict_probe_passed']}",
            flush=True,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
