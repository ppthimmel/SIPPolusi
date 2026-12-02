// k6 load script for POST /v1/routes (issue #111, design subbab 5.5 "Spesifikasi Load/Stress Testing").
//
// Open model: a constant arrival rate (RATE requests per second for DURATION), so a slow system does not slow the
// load down. Run through tests/load/run_load.py, which sets these variables:
//   TARGET       gateway base URL, e.g. https://gateway-87531247158.asia-southeast2.run.app
//   RATE         requests per second
//   DURATION     e.g. "2m"
//   PHASE        label written with every result (warmup, normal, peak, stress-1, ...)
//   PROXY_TOKEN  gateway-proxy-token (optional). With it, every request is its own client, the way the frontend
//                forwards a browser: X-Sippolusi-Client-IP from 198.18.0.0/15 (RFC 2544, reserved for benchmarking),
//                so the per-client rate limit does not cap the test. Never logged.
//   CLIENT_OFFSET first client index for this run, so separate runs never reuse an address
//   PAIR_ORDER   "shuffled" (default): the 250 pairs in a fixed pseudo-random order (seed PAIR_SEED, default 111), so
//                the 3-8 km longer-trips pairs are spread over the run instead of arriving as one block of 50;
//                "file": the order of od_pairs_eai04.json, as in the runs of 1 and 2 December 2026
//
// Each request: one EAI-04 test pair (tests/load/od_pairs_eai04.json, round robin), mode bike (the production route
// model is the bike policy), preference alpha 0, 0.25, 0.5, 0.75, 1, shifted by one every pass over the pairs so each
// pair meets every alpha. Every result goes to the JSON output: status, duration, route_source (policy or baseline
// fallback) and the error code; run_load.py analyses it. At the end one {"summary": ...} line reports k6's own counts,
// including dropped_iterations (requests k6 could not start on time).
import http from "k6/http";
import { SharedArray } from "k6/data";
import { Counter } from "k6/metrics";
import exec from "k6/execution";

function shuffled(items, seed) {
  // Fisher-Yates with mulberry32: the same seed gives the same order on every run.
  let a = seed >>> 0;
  const random = () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const out = items.slice();
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

const pairs = new SharedArray("pairs", () => {
  const all = JSON.parse(open("./od_pairs_eai04.json")).pairs;
  return (__ENV.PAIR_ORDER || "shuffled") === "file" ? all : shuffled(all, Number(__ENV.PAIR_SEED || 111));
});
const ALPHAS = [0, 0.25, 0.5, 0.75, 1];
const RATE = Number(__ENV.RATE || 1);
const PHASE = __ENV.PHASE || "run";
const OFFSET = Number(__ENV.CLIENT_OFFSET || 0);
const fallback = new Counter("route_fallback");
const policy = new Counter("route_policy");

export const options = {
  discardResponseBodies: false,
  summaryTrendStats: ["min", "med", "avg", "p(90)", "p(95)", "p(99)", "max"],
  scenarios: {
    routes: {
      executor: "constant-arrival-rate",
      // k6 needs a whole number per time unit: requests per minute (0.2/s = 12/min, 2.25/s = 135/min).
      rate: Math.max(1, Math.round(RATE * 60)),
      timeUnit: "1m",
      duration: __ENV.DURATION || "1m",
      // Requests still running when the step ends get up to this long to finish. Longer than the 70 s request
      // timeout, so no request is cut off and logged as a transport error (k6's default of 30 s cut 11 slow but
      // successful routes of peak-3 on 2 December 2026 and counted them as timeouts).
      gracefulStop: "75s",
      // Enough VUs that requests are never held back waiting for a free VU: rate x (70 s timeout + margin), all
      // started before the step. Starting them during the step was too slow: on 2 December k6 dropped 19 of 360
      // requests in peak-2, 37 of 540 in peak-3 and 56 of 810 in peak-4. Dropped requests are reported in the
      // summary line (dropped_iterations) and saved in the phase's meta file.
      preAllocatedVUs: Math.min(Math.ceil(RATE * 75), 3000),
      maxVUs: Math.min(Math.ceil(RATE * 75), 3000),
    },
  },
  tags: { phase: PHASE },
};

function clientAddress(n) {
  // 198.18.0.0/15 = 131,072 addresses: 198.18.0.0 - 198.19.255.255.
  const i = (OFFSET + n) % 131072;
  return `198.${18 + (i >> 16)}.${(i >> 8) & 255}.${i & 255}`;
}

export default function () {
  const n = exec.scenario.iterationInTest;
  const pair = pairs[n % pairs.length];
  // 250 pairs and 5 alphas: n % 5 alone would give each pair the same alpha forever (250 is a multiple of 5).
  const alpha = ALPHAS[(n + Math.floor(n / pairs.length)) % ALPHAS.length];
  const body = JSON.stringify({ origin: pair.origin, destination: pair.destination, mode: "bike",
                                preference: { alpha, beta: 1 - alpha } });
  const headers = { "Content-Type": "application/json" };
  if (__ENV.PROXY_TOKEN) {
    headers["X-Sippolusi-Proxy-Token"] = __ENV.PROXY_TOKEN;
    headers["X-Sippolusi-Client-IP"] = clientAddress(n);
  }
  const res = http.post(`${__ENV.TARGET}/v1/routes`, body, { headers, timeout: "70s",
                                                            tags: { od: pair.scenario } });
  let source = "";
  let code = "";
  let reason = "";
  let solver = "";
  try {
    const json = res.json();
    source = (json.metadata && json.metadata.route_source) || "";
    reason = (json.metadata && json.metadata.fallback_reason) || "";
    // Which provider answered, e.g. "weighted:weighted-astar-1" or "morl:morl-route-policy:1" (solver, then the
    // route_policy entry of model_version).
    const m = json.metadata || {};
    solver = `${m.solver || ""}:${(m.model_version && m.model_version.route_policy) || ""}`;
    code = (json.error && (json.error.reason || json.error.code)) || "";
  } catch (e) {
    code = res.status === 0 ? `transport:${res.error_code}` : "unparsable";
  }
  if (source === "baseline") fallback.add(1);
  if (source === "policy") policy.add(1);
  // One line per request for analyze.py (k6 --out json also records http_req_duration per request with these tags).
  console.log(JSON.stringify({ t: Date.now(), phase: PHASE, status: res.status, ms: res.timings.duration,
                               source, reason, solver, code, od: pair.od_id, alpha }));
}

export function handleSummary(data) {
  const count = (name) => (data.metrics[name] ? data.metrics[name].values.count : 0);
  return { stdout: JSON.stringify({ summary: { iterations: count("iterations"),
                                               dropped_iterations: count("dropped_iterations") } }) + "\n" };
}
