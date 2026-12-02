"""Continue the peak steps of a run after a false stop (k6 graceful stop cut requests at the end of a step)."""
import datetime as dt, json, pathlib, sys, time
sys.path.insert(0, sys.argv[1]); import run_load as r
out = pathlib.Path(sys.argv[2]); first_step, rate = int(sys.argv[3]), float(sys.argv[4])
deadline = dt.datetime.fromisoformat(sys.argv[5])
for ext in ("jsonl.gz", "meta.json"):  # keep the cut step as evidence, outside the peak-N series
    src = out / f"peak-{first_step}.{ext}"
    if src.exists():
        src.rename(out / f"cut-peak-{first_step}.{ext}")
meta = out / f"cut-peak-{first_step}.meta.json"
m = json.loads(meta.read_text()); m["phase"] = f"cut-peak-{first_step}"; meta.write_text(json.dumps(m, indent=1) + "\n")
base = r.stats(r.load(out / "normal.jsonl.gz"))
offset = 10_000_000 % 131072 + 50_000  # fresh client addresses
for i in range(first_step, r.MAX_STEPS + 1):
    if r.utc() + dt.timedelta(seconds=r.STEP_S + 75 + 10) > deadline:
        print(f"  not starting peak-{i}: it would end after {deadline:%H:%M} UTC", flush=True); break
    path = r.run_k6(out, f"peak-{i}", rate, r.STEP_S, offset)
    offset += int(rate * r.STEP_S) + 100
    reason = r.stop_reason(r.stats(r.load(path), r.STEP_S), base)
    if reason:
        print(f"  stop: {reason}", flush=True); break
    rate = round(rate * r.STEP_FACTOR, 2)
    time.sleep(10)
print("collecting server-side metrics", flush=True); time.sleep(90); r.report(out)
