#!/usr/bin/env python3
"""Load and stress test of POST /v1/routes on GCP (issue #111; design subbab 5.5, EDO-02, EDO-03).

    PROXY_TOKEN="$(gcloud secrets versions access latest --secret=gateway-proxy-token --project=sippolusi)" \\
        python3 tests/load/run_load.py run            # cold, normal, peak, then stress steps (about 35-40 min)
    python3 tests/load/run_load.py analyze tests/load/results/<run>   # recompute the report from saved results
    python3 tests/load/run_load.py smoke              # 3 requests at 0.2/s from this machine, no token

Phases (rates are requests per second, constant arrival rate, k6 in Docker, tests/load/route_load.js):
  cold    NORMAL_RATE for 60 s straight after the start, without warm-up (the warm-up contrast the issue asks for)
  normal  NORMAL_RATE until >= 1,000 requests (design: "sekurang-kurangnya 1.000 API request setelah fase pemanasan")
  peak    PEAK_RATE until >= 1,000 requests
  stress  from STRESS_START, x STRESS_FACTOR per step of STRESS_STEP_S, until a stop condition (below) or MAX_STEPS

Counting (design 5.5): responses 400, 422 and 429 are left out of the response time (they never reach route
processing); everything else is counted, including fallback routes (route_source baseline), 5xx and client timeouts
(status 0, counted at the 70 s timeout). Error rate (EDO-03) = 5xx and timeouts over all requests. Pass criteria for
normal and peak: p95 < 60 s and error rate < 1%. Stress stops when p95 > 60 s, error rate > 1%, the fallback share
rises sharply over peak (more than 20 percentage points, or more than double), or 429 > 10% (the gateway rejecting
consistently); the last step before that is the maximum service capacity.

The token (gateway-proxy-token) only comes from the PROXY_TOKEN environment variable, is passed to k6 the same way,
and is never written to a file or printed. Results: tests/load/results/<UTC time>/ (one gzipped JSON line per request
and report.json / report.md).
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import math
import os
import pathlib
import re
import shutil
import statistics
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
TARGET = os.environ.get("TARGET", "https://gateway-87531247158.asia-southeast2.run.app")
K6_IMAGE = "grafana/k6:2.4.0"
NORMAL_RATE, PEAK_RATE = 1.0, 2.0
STRESS_START, STRESS_FACTOR, STRESS_STEP_S, MAX_STEPS = 3.0, 1.5, 120, 6
MIN_REQUESTS = 1000
P95_LIMIT_MS = 60_000
ERROR_LIMIT = 0.01
EXCLUDED = {400, 422, 429}
TIMEOUT_MS = 70_000
PROJECT = "sippolusi"


def utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def plan() -> list[tuple[str, float, int]]:
    normal_s = math.ceil(MIN_REQUESTS / NORMAL_RATE) + 10
    peak_s = math.ceil(MIN_REQUESTS / PEAK_RATE) + 10
    return [("cold", NORMAL_RATE, 60), ("normal", NORMAL_RATE, normal_s), ("peak", PEAK_RATE, peak_s)]


def overlaps_data_worker(start: dt.datetime, seconds: float) -> bool:
    """True if [start, start+seconds] touches minute 15-30 of any hour (Cloud Scheduler data-worker-hourly)."""
    t = start
    end = start + dt.timedelta(seconds=seconds)
    while t <= end:
        if 15 <= t.minute < 30:
            return True
        t += dt.timedelta(seconds=30)
    return False


def run_k6(out_dir: pathlib.Path, phase: str, rate: float, seconds: int, offset: int) -> pathlib.Path:
    """One k6 run; the per-request JSON lines k6 prints with console.log go to <phase>.jsonl.gz."""
    env = ["-e", f"TARGET={TARGET}", "-e", f"RATE={rate:g}", "-e", f"DURATION={seconds}s", "-e", f"PHASE={phase}",
           "-e", f"CLIENT_OFFSET={offset}"]
    if os.environ.get("PROXY_TOKEN"):
        env += ["-e", "PROXY_TOKEN"]  # value taken from this process's environment by docker, never on a command line
    cmd = ["docker", "run", "--rm", "-i", "-v", f"{HERE}:/scripts:ro", "-w", "/scripts", *env, K6_IMAGE,
           "run", "--quiet", "--no-color", "--log-format=raw", "route_load.js"]
    started = utc()
    print(f"{started:%H:%M:%S} {phase}: {rate:g} req/s for {seconds} s", flush=True)
    proc = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ})
    path = out_dir / f"{phase}.jsonl.gz"
    lines = [l for l in (proc.stdout + "\n" + proc.stderr).splitlines() if l.startswith('{"t":')]
    with gzip.open(path, "wt") as f:
        f.write("\n".join(lines) + ("\n" if lines else ""))
    meta = {"phase": phase, "rate": rate, "seconds": seconds, "start": started.isoformat(), "end": utc().isoformat(),
            "k6_exit": proc.returncode, "requests": len(lines)}
    (out_dir / f"{phase}.meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    if not lines:
        tail = "\n".join((proc.stderr or proc.stdout).splitlines()[-15:])
        print(f"  no results from k6 (exit {proc.returncode}):\n{tail}", file=sys.stderr)
    return path


def load(path: pathlib.Path) -> list[dict]:
    with gzip.open(path, "rt") as f:
        return [json.loads(l) for l in f if l.strip()]


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def stats(rows: list[dict], seconds: float | None = None) -> dict:
    status = {}
    for r in rows:
        status[str(r["status"])] = status.get(str(r["status"]), 0) + 1
    counted = [r for r in rows if r["status"] not in EXCLUDED]
    times = [TIMEOUT_MS if r["status"] == 0 else r["ms"] for r in counted]
    errors = sum(1 for r in rows if r["status"] == 0 or r["status"] >= 500)
    ok = [r for r in rows if r["status"] == 200]
    baseline = sum(1 for r in ok if r["source"] == "baseline")
    rejected_429 = status.get("429", 0)
    codes, reasons, solvers = {}, {}, {}
    for r in rows:
        if r["status"] == 200:
            solvers[r.get("solver") or "(none)"] = solvers.get(r.get("solver") or "(none)", 0) + 1
        if r["code"]:
            codes[r["code"]] = codes.get(r["code"], 0) + 1
        if r.get("source") == "baseline":
            key = r.get("reason") or "(none)"
            reasons[key] = reasons.get(key, 0) + 1
    return {
        "requests": len(rows), "achieved_rps": round(len(rows) / seconds, 2) if seconds else None,
        "status": dict(sorted(status.items())), "error_codes": dict(sorted(codes.items(), key=lambda x: -x[1])),
        "fallback_reasons": dict(sorted(reasons.items(), key=lambda x: -x[1])),
        "solvers": dict(sorted(solvers.items(), key=lambda x: -x[1])),
        "counted_for_latency": len(counted), "excluded_400_422_429": len(rows) - len(counted),
        "p50_ms": round(pct(times, 0.50) or 0), "p95_ms": round(pct(times, 0.95) or 0),
        "p99_ms": round(pct(times, 0.99) or 0), "max_ms": round(max(times)) if times else 0,
        "mean_ms": round(statistics.fmean(times)) if times else 0,
        "error_rate": round(errors / len(rows), 4) if rows else None,
        "fallback_share": round(baseline / len(ok), 4) if ok else None,
        "rate_limited_share": round(rejected_429 / len(rows), 4) if rows else None,
    }


def passes(s: dict) -> bool:
    return s["requests"] > 0 and s["p95_ms"] < P95_LIMIT_MS and (s["error_rate"] or 0) < ERROR_LIMIT


def stop_reason(step: dict, peak: dict) -> str | None:
    if step["requests"] == 0:
        return "no results"
    if step["p95_ms"] > P95_LIMIT_MS:
        return f"p95 {step['p95_ms']} ms > 60 s (EDO-02)"
    if (step["error_rate"] or 0) > ERROR_LIMIT:
        return f"error rate {step['error_rate']:.2%} > 1% (EDO-03)"
    fb, fb0 = step["fallback_share"] or 0, peak["fallback_share"] or 0
    if fb - fb0 > 0.20 or (fb0 > 0 and fb > 2 * fb0 and fb - fb0 > 0.05):
        return f"fallback share {fb:.1%} vs {fb0:.1%} at peak"
    if (step["rate_limited_share"] or 0) > 0.10:
        return f"429 share {step['rate_limited_share']:.1%} (gateway rejecting)"
    return None


def gcloud_json(*args: str) -> object:
    gc = shutil.which("gcloud") or "gcloud"
    out = subprocess.run([gc, *args, f"--project={PROJECT}", "--format=json"], capture_output=True, text=True)
    return json.loads(out.stdout or "null") if out.returncode == 0 else None


def gateway_durations(start: str, end: str) -> dict:
    """Server-side view: the gateway's access log duration_s for POST /v1/routes in [start, end] (design EDO-02
    measures from the gateway). Only status, path and duration are logged (PNF-06)."""
    flt = (f'resource.type="cloud_run_revision" AND resource.labels.service_name="gateway" AND '
           f'jsonPayload.path="/v1/routes" AND jsonPayload.method="POST" AND timestamp>="{start}" AND timestamp<="{end}"')
    rows = gcloud_json("logging", "read", flt, "--limit=20000", "--freshness=1d") or []
    times, status = [], {}
    for e in rows:
        p = e.get("jsonPayload", {})
        st = int(p.get("status", 0))
        status[str(st)] = status.get(str(st), 0) + 1
        if st not in EXCLUDED:
            times.append(float(p.get("duration_s", 0)) * 1000)
    return {"log_lines": len(rows), "status": dict(sorted(status.items())),
            "p50_ms": round(pct(times, 0.5) or 0), "p95_ms": round(pct(times, 0.95) or 0),
            "max_ms": round(max(times)) if times else 0}


def cloud_metrics(start: str, end: str) -> dict:
    """Peaks of the Cloud Run and Cloud SQL metrics over the run (Cloud Monitoring, 60 s alignment)."""
    import urllib.parse
    import urllib.request
    gc = shutil.which("gcloud") or "gcloud"
    token = subprocess.run([gc, "auth", "print-access-token"], capture_output=True, text=True).stdout.strip()
    queries = {
        "cache_api_cpu_p99": ('run.googleapis.com/container/cpu/utilizations', 'resource.labels.service_name="cache-api"',
                              "ALIGN_PERCENTILE_99"),
        "cache_api_instances_max": ('run.googleapis.com/container/instance_count',
                                    'resource.labels.service_name="cache-api"', "ALIGN_MAX"),
        "gateway_instances_max": ('run.googleapis.com/container/instance_count', 'resource.labels.service_name="gateway"',
                                  "ALIGN_MAX"),
        "cloudsql_cpu_max": ('cloudsql.googleapis.com/database/cpu/utilization', "", "ALIGN_MAX"),
        "cloudsql_memory_max": ('cloudsql.googleapis.com/database/memory/utilization', "", "ALIGN_MAX"),
        "cloudsql_backends_max": ('cloudsql.googleapis.com/database/postgresql/num_backends', "", "ALIGN_MAX"),
    }
    out = {}
    for name, (metric, extra, aligner) in queries.items():
        flt = f'metric.type="{metric}"' + (f" AND {extra}" if extra else "")
        q = {"filter": flt, "interval.startTime": start, "interval.endTime": end,
             "aggregation.alignmentPeriod": "60s", "aggregation.perSeriesAligner": aligner}
        if "instances" in name or "backends" in name:
            q.update({"aggregation.crossSeriesReducer": "REDUCE_SUM"})
        url = "https://monitoring.googleapis.com/v3/projects/sippolusi/timeSeries?" + urllib.parse.urlencode(q)
        try:
            data = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})))
            vals = [float(p["value"].get("doubleValue", p["value"].get("int64Value", 0)))
                    for t in data.get("timeSeries", []) for p in t["points"]]
            out[name] = round(max(vals), 3) if vals else None
        except Exception as exc:  # metrics are context, not the result
            out[name] = f"unavailable ({type(exc).__name__})"
    return out


def report(out_dir: pathlib.Path) -> dict:
    metas = sorted((json.loads(p.read_text()) for p in out_dir.glob("*.meta.json")), key=lambda m: m["start"])
    result = {"target": TARGET, "phases": []}
    peak = None
    for m in metas:
        rows = load(out_dir / f"{m['phase']}.jsonl.gz")
        s = stats(rows, m["seconds"])
        entry = {**m, **s}
        if m["phase"] in ("normal", "peak"):
            entry["pass"] = passes(s)
        if m["phase"] == "peak":
            peak = s
        if m["phase"].startswith("stress") and peak:
            entry["stop_reason"] = stop_reason(s, peak)
        entry["server_side_gateway"] = gateway_durations(m["start"], m["end"])
        entry["cloud_metrics"] = cloud_metrics(m["start"], m["end"])
        result["phases"].append(entry)
    stress = [p for p in result["phases"] if p["phase"].startswith("stress")]
    healthy = [p for p in stress if not p.get("stop_reason")]
    result["max_capacity_rps"] = healthy[-1]["rate"] if healthy else (peak and PEAK_RATE)
    result["stopped_by"] = next((p["stop_reason"] for p in stress if p.get("stop_reason")), None)
    (out_dir / "report.json").write_text(json.dumps(result, indent=1) + "\n")
    lines = ["| Phase | Rate (req/s) | Requests | Status | Counted | p50 (s) | p95 (s) | p99 (s) | Max (s) | Errors | "
             "Fallback | Gateway p95 (s) | Result |", "|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for p in result["phases"]:
        verdict = ("lulus" if p.get("pass") else "gagal") if "pass" in p else (p.get("stop_reason") or "")
        lines.append(f"| {p['phase']} | {p['rate']:g} | {p['requests']} | {p['status']} | {p['counted_for_latency']} | "
                     f"{p['p50_ms']/1000:.2f} | {p['p95_ms']/1000:.2f} | {p['p99_ms']/1000:.2f} | {p['max_ms']/1000:.2f} | "
                     f"{(p['error_rate'] or 0):.2%} | {(p['fallback_share'] or 0):.1%} | "
                     f"{p['server_side_gateway']['p95_ms']/1000:.2f} | {verdict} |")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return result


def cmd_run(args) -> int:
    if not os.environ.get("PROXY_TOKEN"):
        print("PROXY_TOKEN is not set: every request would be one client and the gateway would rate-limit the test.",
              file=sys.stderr)
        return 2
    steps = plan()
    stress_s = MAX_STEPS * (STRESS_STEP_S + 10)
    total = sum(s for _, _, s in steps) + 10 * len(steps) + stress_s
    start = utc()
    if overlaps_data_worker(start, total) and not args.allow_overlap:
        print(f"the run (up to {total/60:.0f} min) would overlap a Data Worker cycle (minute 15-30); start after minute "
              "30, or pass --allow-overlap", file=sys.stderr)
        return 2
    out_dir = HERE / "results" / f"{start:%Y%m%dT%H%M%SZ}"
    out_dir.mkdir(parents=True)
    offset = 0
    for phase, rate, seconds in steps:
        run_k6(out_dir, phase, rate, seconds, offset)
        offset += int(rate * seconds) + 100
        time.sleep(10)
    peak = stats(load(out_dir / "peak.jsonl.gz"))
    rate = STRESS_START
    for i in range(1, MAX_STEPS + 1):
        path = run_k6(out_dir, f"stress-{i}", rate, STRESS_STEP_S, offset)
        offset += int(rate * STRESS_STEP_S) + 100
        reason = stop_reason(stats(load(path), STRESS_STEP_S), peak)
        if reason:
            print(f"  stop: {reason}")
            break
        rate = round(rate * STRESS_FACTOR, 2)
        time.sleep(10)
    print(f"results in {out_dir.relative_to(HERE.parents[1])}; collecting server-side metrics")
    time.sleep(90)  # Cloud Monitoring and Logging lag a minute or two
    report(out_dir)
    return 0


def cmd_smoke(_args) -> int:
    out_dir = HERE / "results" / f"smoke-{utc():%Y%m%dT%H%M%SZ}"
    out_dir.mkdir(parents=True)
    saved = os.environ.pop("PROXY_TOKEN", None)
    try:
        run_k6(out_dir, "smoke", 0.2, 15, 0)
    finally:
        if saved is not None:
            os.environ["PROXY_TOKEN"] = saved
    rows = load(out_dir / "smoke.jsonl.gz")
    print(json.dumps(stats(rows, 15), indent=1))
    shutil.rmtree(out_dir)
    return 0 if rows else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--allow-overlap", action="store_true")
    a = sub.add_parser("analyze")
    a.add_argument("dir")
    sub.add_parser("smoke")
    args = parser.parse_args()
    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "analyze":
        report(pathlib.Path(args.dir))
        return 0
    return cmd_smoke(args)


if __name__ == "__main__":
    sys.exit(main())
