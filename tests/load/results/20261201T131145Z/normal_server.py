"""Server-side evidence for the interrupted normal phase (k6 output was lost when the run was stopped)."""
import json, subprocess, sys, collections, urllib.request, urllib.parse, math
START, END = "2026-12-01T13:12:57Z", "2026-12-01T13:24:30Z"
def logs(flt):
    out = subprocess.run(["gcloud", "logging", "read", flt, "--limit=20000", "--freshness=30d", "--format=json",
                          "--project=sippolusi"], capture_output=True, text=True)
    if out.returncode != 0:  # a failed read must not look like "no log lines"
        sys.exit(f"gcloud logging read failed: {out.stderr.strip()}")
    return json.loads(out.stdout or "[]")
def pct(v, q):
    s = sorted(v); k = (len(s) - 1) * q; lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)
gw = logs(f'resource.type="cloud_run_revision" AND resource.labels.service_name="gateway" AND jsonPayload.path="/v1/routes" '
          f'AND jsonPayload.method="POST" AND timestamp>="{START}" AND timestamp<="{END}"')
if not gw:  # the gateway logged every test request: an empty read means the logs expired or are not readable
    sys.exit("no gateway log lines for the test window (logs are kept 30 days); saved evidence left unchanged")
rows = sorted(((e["timestamp"], int(e["jsonPayload"].get("status", 0)), float(e["jsonPayload"].get("duration_s", 0)))
               for e in gw))
counted = [d * 1000 for _, s, d in rows if s not in (400, 422, 429)]
status = collections.Counter(s for _, s, _ in rows)
per_min = collections.defaultdict(collections.Counter)
for t, s, d in rows:
    per_min[t[11:16]][str(s)] += 1
ca = logs(f'resource.type="cloud_run_revision" AND resource.labels.service_name="cache-api" AND NOT logName:"requests" '
          f'AND (textPayload:"cache_unavailable" OR textPayload:"query_timeout") AND timestamp>="{START}" AND timestamp<="{END}"')
ca_msgs = collections.Counter()
for e in ca:
    m = e.get("textPayload") or ""
    for key in ("cache_unavailable", "query_timeout", "statement_timeout"):
        if key in m:
            ca_msgs[key] += 1
sql = logs(f'resource.type="cloudsql_database" AND severity>=ERROR AND timestamp>="2026-12-01T13:11:00Z" AND timestamp<="{END}"')
sql_err = sorted({(e["timestamp"][:19] + "Z", (e.get("textPayload") or "").split("ERROR:")[-1].strip()[:80]) for e in sql})
tok = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True).stdout.strip()
if not tok:
    sys.exit("gcloud auth print-access-token gave no token (not logged in?)")
def metric(m, aligner="ALIGN_MAX", extra="", reducer=None):
    p = {"filter": f'metric.type="{m}"' + extra, "interval.startTime": "2026-12-01T13:08:00Z",
         "interval.endTime": "2026-12-01T13:26:00Z", "aggregation.alignmentPeriod": "60s",
         "aggregation.perSeriesAligner": aligner}
    if reducer: p["aggregation.crossSeriesReducer"] = reducer
    d = json.load(urllib.request.urlopen(urllib.request.Request(
        "https://monitoring.googleapis.com/v3/projects/sippolusi/timeSeries?" + urllib.parse.urlencode(p),
        headers={"Authorization": f"Bearer {tok}"})))
    out = {}
    for t in d.get("timeSeries", []):
        for pt in t["points"]:
            v = pt["value"]; out[pt["interval"]["endTime"][11:16]] = round(float(v.get("doubleValue", v.get("int64Value", 0))), 3)
    return dict(sorted(out.items()))
cr = ' AND resource.labels.service_name="%s"'
result = {
    "note": "normal phase stopped at 13:24 UTC after 503s at 1 req/s; k6 per-request output was lost, "
            "so these figures come from the gateway access log (duration_s, design EDO-02) and Cloud Monitoring",
    "window": [START, END],
    "gateway": {"requests": len(rows), "status": {str(k): v for k, v in sorted(status.items())},
                "error_rate": round(sum(v for k, v in status.items() if k >= 500) / len(rows), 4),
                "counted_for_latency": len(counted), "p50_ms": round(pct(counted, .5)), "p95_ms": round(pct(counted, .95)),
                "p99_ms": round(pct(counted, .99)), "max_ms": round(max(counted))},
    "gateway_per_minute": {k: dict(v) for k, v in sorted(per_min.items())},
    "gateway_5xx": [{"t": t.rstrip("Z")[:23] + "Z", "status": s, "duration_s": round(d, 2)} for t, s, d in rows if s >= 500],
    "cache_api_warnings": dict(ca_msgs),
    "cloudsql_errors": [{"t": t, "error": m} for t, m in sql_err],
    "metrics_per_minute": {
        "cloudsql_cpu": metric("cloudsql.googleapis.com/database/cpu/utilization"),
        "cloudsql_memory": metric("cloudsql.googleapis.com/database/memory/utilization"),
        "cloudsql_backends": metric("cloudsql.googleapis.com/database/postgresql/num_backends", reducer="REDUCE_SUM"),
        "cloudsql_disk_read_ops_per_s": metric("cloudsql.googleapis.com/database/disk/read_ops_count", aligner="ALIGN_RATE"),
        "cache_api_cpu_p99": metric("run.googleapis.com/container/cpu/utilizations", "ALIGN_PERCENTILE_99", cr % "cache-api", "REDUCE_MAX"),
        "cache_api_instances": metric("run.googleapis.com/container/instance_count", extra=cr % "cache-api", reducer="REDUCE_SUM"),
        "gateway_instances": metric("run.googleapis.com/container/instance_count", extra=cr % "gateway", reducer="REDUCE_SUM"),
    },
}
if not any(result["metrics_per_minute"].values()):
    sys.exit("no Cloud Monitoring data for the test window (metrics are kept 6 weeks); saved evidence left unchanged")
json.dump(result, open(sys.argv[1], "w"), indent=1); print(json.dumps(result["gateway"]), result["cache_api_warnings"], len(result["cloudsql_errors"]))
