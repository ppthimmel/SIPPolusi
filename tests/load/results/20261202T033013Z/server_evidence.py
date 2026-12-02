"""Server-side evidence for the run of 2 December 2026 (results/20261202T033013Z), beside report.json:
where the 429s came from, what the cut first attempt of peak-3 looked like at the gateway, the Cache API's
memory loads, and per-minute Cloud Run / Cloud SQL metrics. Needs read access to Cloud Logging and Monitoring.

    python3 tests/load/results/20261202T033013Z/server_evidence.py tests/load/results/20261202T033013Z
"""
import collections, json, math, pathlib, subprocess, sys, urllib.parse, urllib.request

out_dir = pathlib.Path(sys.argv[1])
START, END = "2026-12-02T03:29:00Z", "2026-12-02T04:08:00Z"


def logs(flt):
    out = subprocess.run(["gcloud", "logging", "read", flt, "--limit=50000", "--freshness=30d", "--format=json",
                          "--project=sippolusi"], capture_output=True, text=True)
    if out.returncode != 0:  # a failed read must not look like "no log lines"
        sys.exit(f"gcloud logging read failed: {out.stderr.strip()}")
    return json.loads(out.stdout or "[]")


def pct(v, q):
    s = sorted(v); k = (len(s) - 1) * q; lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


metas = sorted((json.loads(p.read_text()) for p in out_dir.glob("*.meta.json")), key=lambda m: m["start"])
# Cloud Run's own 429s never reach NGINX: they are only in the request log of the gateway service.
run429 = logs(f'resource.type="cloud_run_revision" AND logName:"requests" AND httpRequest.status=429 '
              f'AND timestamp>="{START}" AND timestamp<="{END}"')
by_phase = collections.Counter()
messages = collections.Counter((e["resource"]["labels"].get("service_name"), (e.get("textPayload") or "")[:90]) for e in run429)
for e in run429:
    t = e["timestamp"]
    for m in metas:
        if m["start"][:19] <= t[:19] <= m["end"][:19]:
            by_phase[m["phase"]] += 1
# The first attempt of peak-3, cut by k6's 30 s graceful stop: what the gateway logged for it.
cut = next(m for m in metas if m["phase"] == "cut-peak-3")
gw = logs(f'resource.type="cloud_run_revision" AND resource.labels.service_name="gateway" AND jsonPayload.path="/v1/routes" '
          f'AND timestamp>="{cut["start"][:19]}Z" AND timestamp<="2026-12-02T03:50:00Z"')
if not gw:  # the gateway logged every test request: an empty read means the logs expired or are not readable
    sys.exit("no gateway log lines for the test window (logs are kept 30 days); saved evidence left unchanged")
cut_status = collections.Counter(int(e["jsonPayload"].get("status", 0)) for e in gw)
cut_durations = [float(e["jsonPayload"].get("duration_s", 0)) for e in gw]
# Cache API: memory loads, fallback refusals, database errors.
ca = logs(f'resource.type="cloud_run_revision" AND resource.labels.service_name="cache-api" AND NOT logName:"requests" '
          f'AND (textPayload:"loaded into memory" OR textPayload:"not loaded" OR textPayload:"route_busy" '
          f'OR textPayload:"cache_unavailable" OR textPayload:"Starting" OR textPayload:"Application startup") '
          f'AND timestamp>="{START}" AND timestamp<="{END}"')
cache_api = sorted({(e["timestamp"][:19] + "Z", (e.get("textPayload") or "")[:200].split("    ", 1)[-1]) for e in ca})

tok = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True).stdout.strip()
if not tok:
    sys.exit("gcloud auth print-access-token gave no token (not logged in?)")


def metric(m, aligner="ALIGN_MAX", extra="", reducer=None):
    p = {"filter": f'metric.type="{m}"' + extra, "interval.startTime": START, "interval.endTime": END,
         "aggregation.alignmentPeriod": "60s", "aggregation.perSeriesAligner": aligner}
    if reducer: p["aggregation.crossSeriesReducer"] = reducer
    d = json.load(urllib.request.urlopen(urllib.request.Request(
        "https://monitoring.googleapis.com/v3/projects/sippolusi/timeSeries?" + urllib.parse.urlencode(p),
        headers={"Authorization": f"Bearer {tok}"})))
    vals = {}
    for t in d.get("timeSeries", []):
        for pt in t["points"]:
            v = pt["value"]; vals[pt["interval"]["endTime"][11:16]] = round(float(v.get("doubleValue", v.get("int64Value", 0))), 3)
    return dict(sorted(vals.items()))


svc = ' AND resource.labels.service_name="%s"'
result = {
    "window": [START, END],
    "cloud_run_429": {"total": len(run429), "by_phase": dict(by_phase),
                      "messages": [{"service": s, "message": m, "count": n} for (s, m), n in messages.most_common()]},
    "cut_peak_3_at_gateway": {"log_lines": len(gw), "status": {str(k): v for k, v in sorted(cut_status.items())},
                              "max_duration_s": round(max(cut_durations), 2) if cut_durations else None,
                              "p95_duration_s": round(pct(cut_durations, .95), 2) if cut_durations else None},
    "cache_api_log": [{"t": t, "line": l} for t, l in cache_api],
    "metrics_per_minute": {
        "cache_api_cpu_p99": metric("run.googleapis.com/container/cpu/utilizations", "ALIGN_PERCENTILE_99", svc % "cache-api", "REDUCE_MAX"),
        "cache_api_instances": metric("run.googleapis.com/container/instance_count", extra=svc % "cache-api", reducer="REDUCE_SUM"),
        "cache_api_memory_p99": metric("run.googleapis.com/container/memory/utilizations", "ALIGN_PERCENTILE_99", svc % "cache-api", "REDUCE_MAX"),
        "gateway_instances": metric("run.googleapis.com/container/instance_count", extra=svc % "gateway", reducer="REDUCE_SUM"),
        "gateway_cpu_p99": metric("run.googleapis.com/container/cpu/utilizations", "ALIGN_PERCENTILE_99", svc % "gateway", "REDUCE_MAX"),
        "cloudsql_cpu": metric("cloudsql.googleapis.com/database/cpu/utilization"),
        "cloudsql_backends": metric("cloudsql.googleapis.com/database/postgresql/num_backends", reducer="REDUCE_SUM"),
    },
}
if not any(result["metrics_per_minute"].values()):
    sys.exit("no Cloud Monitoring data for the test window (metrics are kept 6 weeks); saved evidence left unchanged")
(out_dir / "server-evidence.json").write_text(json.dumps(result, indent=1) + "\n")
print(json.dumps({k: result[k] for k in ("cloud_run_429", "cut_peak_3_at_gateway")}, indent=1))
for x in result["cache_api_log"][:12]: print(x)
