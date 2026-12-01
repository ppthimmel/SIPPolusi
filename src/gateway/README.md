# API Gateway (NGINX custom)

Single public entry point for API requests (design document Table 3.2:
API Gateway → NGINX). Railway's edge terminates TLS and forwards to this
service; NGINX applies per-address rate limits and forwards the public API to
the Cache API over Railway's private network. Nothing else is exposed.

| Path | Behaviour |
|---|---|
| `GET /healthz` | Gateway liveness, answered by NGINX itself (Railway health check). Never touches an upstream; not rate limited. |
| `GET /gateway-health` | The same answer for Cloud Run, which reserves paths ending in `z` and never forwards `/healthz` to the container. |
| `POST /v1/routes` (exact path; `OPTIONS` also passes, any other method gets `405`) | Rate limited, then proxied to `CACHE_API_UPSTREAM` (IRouteQuery, TI-SE-08). Body at most 16 KiB. |
| `GET /v1/exposure-surface` (exact path; `OPTIONS` also passes, any other method gets `405`) | Rate limited, then proxied to `CACHE_API_UPSTREAM` (IExposureSurface, TI-SE-08). |
| `POST /v1/geocode/search`, `POST /v1/geocode/reverse` (exact paths; `OPTIONS` also passes, any other method gets `405`) | Rate limited per client and over all clients, then proxied to `CACHE_API_UPSTREAM` (TI-SE-12). Body at most 2 KiB. |
| anything else | `404 not_found`, answered by the gateway. This includes the Cache API's `/v1/osm/*` and `/v1/pollution/*` reads, its `/v1/routes/*` inspection endpoints (`/solve`, `/plan`, `/solver-input`), `/docs`, every `/health*`, and the backend. |

Those paths are the whole public contract (`src/backend/public_api`,
`openapi.json`); they are what the Frontend calls. Internal services reach the
Cache API and the backend directly over the private network (TI-DO-04).

The upstream receives the location's own path plus the query string unchanged,
not the raw request path: NGINX matches locations on the normalised path, so a
request for `/v1/osm/x/../../routes` reaches the Cache API as `/v1/routes`, never
in its raw form.

All proxied paths share the same timeouts: connect 2 s, read/send 10 s
(Table 3.15; read/send set by `GATEWAY_UPSTREAM_TIMEOUT_S`, see Configuration).
Connecting takes milliseconds on the private network, so a connection that does
not open within 2 s is treated as an unreachable Cache API. The frontend container forwards its `/v1/*` here, so this file
is the only place that maps paths to services.

## Rate limiting

Per client address and per path (design Table 3.5 `enforce_rate_limit`,
Table 3.15, PNF-05). NGINX's `limit_req` with `nodelay` behaves as a token
bucket: the burst passes at once, then one request per refill interval.

| Path | Rate | Burst | Quick requests that pass | `Retry-After` |
|---|---|---|---|---|
| `POST /v1/routes` | 20 per minute (1 per 3 s) | 5 | 6 | `3` |
| `GET /v1/exposure-surface` | 60 per minute (1 per s) | 10 | 11 | `1` |
| `POST /v1/geocode/*`, per client (one bucket for both paths) | 60 per minute (1 per s) | 10 | 11 | `1` |
| `POST /v1/geocode/*`, all clients together | 5 per s | 10 | 11 | `1` |

Table 3.15 gives no burst for the heatmap; 10 covers a few quick pans after the
Frontend's 500 ms debounce. A refused request gets `429 rate_limited` with
`Retry-After` set to one refill interval, the same wait in the message, and
never reaches the Cache API:

```
HTTP/1.1 429 Too Many Requests
Content-Type: application/json
Retry-After: 3
X-Request-ID: 8559dff2cf948f8b901bdbcb4e981d21

{"error":{"code":"rate_limited","message":"Terlalu banyak permintaan. Coba lagi dalam 3 detik.","request_id":"8559dff2cf948f8b901bdbcb4e981d21"}}
```

**Client address.** The TCP peer is never the caller: on Cloud Run it is
Google's proxy. The gateway takes the client address from:

1. `X-Sippolusi-Client-IP`, only when `X-Sippolusi-Proxy-Token` equals
   `GATEWAY_PROXY_TOKEN`. The Frontend sends both (it proxies the browser's API
   calls, so the last `X-Forwarded-For` entry would be the Frontend itself). On
   GCP the token is the Secret Manager secret `gateway-proxy-token`, given to
   both services; unset, the gateway generates a random one at start, so the
   header is never trusted by accident.
2. Otherwise the last entry of `GATEWAY_CLIENT_ADDRESS_HEADER`, through
   NGINX's `real_ip` (`real_ip_recursive off`). With the default
   `X-Forwarded-For`, Cloud Run's front end appends the address of the peer that
   connected to it, so a caller can add entries to the left but cannot change
   the last one.
3. Without a valid value in that header, the TCP peer.

`X-Real-IP` is no longer read on Cloud Run. Until 1 December 2026 it was
trusted from any peer, which on Cloud Run let any caller pick a fresh bucket by
sending it, and left every browser without it sharing Google's proxy address
(issue #111). The header used in step 2 is `GATEWAY_CLIENT_ADDRESS_HEADER`
(`X-Forwarded-For` by default); on Railway set it, and the frontend's
`FRONTEND_CLIENT_ADDRESS_HEADER`, to `X-Real-IP`, which Railway's edge is known
to overwrite (its `X-Forwarded-For` handling was never verified).

**Token rotation.** Both services read a pinned version of
`gateway-proxy-token` (`PROXY_TOKEN_VERSION` in `scripts/gcp/deploy.sh`), so
they always agree. To rotate: add a version
(`printf '%s' "$NEW" | gcloud secrets versions add gateway-proxy-token --data-file=-`),
raise `PROXY_TOKEN_VERSION`, and deploy both services. Until both run the new
version, the access log shows `proxy_token: mismatch` and browsers share the
frontend's bucket; a trailing newline in the value is ignored.
**Do not put a CDN or load balancer in front of the gateway without revisiting
this**: the last `X-Forwarded-For` entry would be the CDN.

**What one bucket covers.**

- **IPv6 clients are keyed by their /64**, not the full address: one user
  usually holds a whole /64 and could otherwise rotate addresses for a fresh
  bucket. The `$rate_limit_key` map spells the /64 out from NGINX's canonical
  text, so every written form of an address in that /64 lands in one bucket
  (tested). IPv4-mapped addresses (`::ffff:a.b.c.d`) count as the IPv4 address.
- **Users behind one NAT share a bucket.** A campus or office network that
  leaves through one public address gets 20 route requests per minute in total,
  as Table 3.15 specifies per address. For a demo with many people on one
  network, expect 429s after the burst; the Frontend shows the wait from
  `Retry-After`.
- **Locally, a caller can choose its address.** In compose nothing appends to
  `X-Forwarded-For`, so the last entry a caller sends is used: set it to test
  per-client limits (`curl -H 'X-Forwarded-For: 198.51.100.7' ...`), as
  `tests/run.sh` does. Without it, the host's bridge address is used.

Wrong methods are refused (`405`) before the rate limit, so they use up no
bucket and never reach the Cache API.

## Errors

Errors produced by the gateway itself use the uniform schema
`{"error": {"code", "message", "request_id"}}` (design Table 3.16):

| Status | `code` | When |
|---|---|---|
| 404 | `not_found` | Path not exposed |
| 405 | `method_not_allowed` | Method other than the path's own (`POST` or `GET`) or `OPTIONS`; `Allow` lists them |
| 413 | `payload_too_large` | Body over 16 KiB on `POST /v1/routes` |
| 429 | `rate_limited` | Rate limit above exceeded; `Retry-After` in seconds |
| 502 | `upstream_unavailable` | The Cache API cannot be reached: refused, its name does not resolve (e.g. while it redeploys), or no connection within 2 s (e.g. it stopped and its old address is still in the 10 s resolver cache; TI-SE-10 D-02) |
| 504 | `upstream_timeout` | The Cache API accepted the connection but did not answer within `GATEWAY_UPSTREAM_TIMEOUT_S` (10 s) |

Error responses from the Cache API itself (400, 422, 503, …) are passed through
unchanged. `/healthz` keeps answering 200 while the Cache API is down, so an
upstream outage never blocks a gateway deploy.

Every response carries exactly one `X-Request-ID`; the same ID is sent to the
upstream and written to the access log. Upstreams also receive
`X-Request-Received-At` (epoch seconds with millisecond precision, NGINX
`$msec`), from which the Cache API counts its 8 s latency budget (design
Table 3.5).

## Configuration

| Variable | Required | Notes |
|---|---|---|
| `CACHE_API_UPSTREAM` | yes | `http(s)://host:port` and nothing else: port required (1–65535); no user-info, path, trailing slash, query or fragment. Host is a DNS name, IPv4, or bracketed IPv6 (`[fd12::1]`). Railway: `http://${{cache-api.RAILWAY_PRIVATE_DOMAIN}}:${{cache-api.PORT}}` (use the Cache API service's actual name); compose: `http://cache_api:8000` |
| `PORT` | no | Railway injects it; image default `8080` |
| `GATEWAY_UPSTREAM_TIMEOUT_S` | no | Proxy read/send timeout in whole seconds, 1–300; image default `10` (Table 3.15). Raise it only together with the Cache API's `ROUTE_SOLVER_BUDGET_MS` and `ROUTE_SOLVER_GATEWAY_TIMEOUT_MS` (kept below it) and the frontend's `VITE_ROUTE_TIMEOUT_MS` (kept above it); otherwise the lowest of them still ends the request. The frontend container's own proxy uses the nginx default of 60 s, so keep this below 60 |

`BACKEND_UPSTREAM` is no longer read: no public path goes to the backend. A
value left in the Railway service's variables is ignored and can be deleted.

`docker-entrypoint.d/10-validate-env.sh` checks the variables before NGINX starts and
stops the container (exit 1) with a message naming the variable. A rejected
upstream value is never printed, since it may hold a pasted credential:

```
gateway: invalid configuration: CACHE_API_UPSTREAM is not a valid upstream; expected scheme://host:port, e.g. http://cache-api.railway.internal:8000, with no user:password@, path, trailing slash, query or fragment (value not shown)
```

The template is rendered by the official image's entrypoint (envsubst limited
to `PORT`, `CACHE_API_UPSTREAM`, `GATEWAY_UPSTREAM_TIMEOUT_S`, `NGINX_LOCAL_RESOLVERS`).

## Tests

`tests/run.sh` runs in the Dockerfile's `test` stage, and the default target
depends on it, so every build (including Railway's) runs it and a failure
fails the build. It needs no network and takes about 15 seconds, most of it the
504 case waiting out the real 10 s timeout:

1. the validator accepts valid upstreams (compose names, Railway private
   domains, IPv4, bracketed IPv6) and rejects malformed ones (missing or
   invalid port, user-info, path, query, fragment, whitespace, line breaks,
   `;`, quotes, `$`), without the rejected value reaching the output; a
   missing `BACKEND_UPSTREAM` is accepted;
2. the real entrypoint renders the template and `nginx -t` accepts it;
3. against a stub Cache API, `POST /v1/routes` and `GET /v1/exposure-surface`
   reach it with the query string unchanged and the same `X-Request-ID`
   upstream and in the response; raw paths with `..` or `%2E%2E` reach it only
   as the public path; every other path (the Cache API's internal and
   inspection endpoints, `/v1/*` near misses, health endpoints, `/docs`, `/`)
   gets the gateway's `404`; other methods get `405` with `Allow`, use up no
   rate-limit bucket, and `OPTIONS` still passes; bodies over 16 KiB get `413`, and an accepted
   16 000-byte body stays in memory (no temp-file warning in the error log);
4. rate limiting: 6 quick `POST /v1/routes` from one address pass and the 7th
   gets `429 rate_limited` with `Retry-After: 3`; another address is not
   affected; the refused address passes again after 3 s; 11 quick heatmap
   requests pass and the 12th gets `429` with `Retry-After: 1`; the two limits
   are separate; IPv6 addresses written in different forms share their /64's
   bucket and another /64 does not; IPv4-mapped shares the IPv4 bucket; 30
   quick `/healthz` all get 200; no rejection reaches the error log;
5. upstream failures: a refused connection gives `502 upstream_unavailable`; an
   upstream that accepts but never answers gives `504 upstream_timeout` after
   10 s; a connection that never opens gives `502` within the 2 s connect
   timeout (skipped on build networks that accept every TCP connection, such as
   Docker Desktop's); `/healthz` still answers 200.

```bash
docker build --target test src/gateway
```

Results, the same checks against the real Cache API in compose, and the
diagram of the public path: [`docs/devops/verification-TI-DO-05-gateway.md`](../../docs/devops/verification-TI-DO-05-gateway.md).

## Logs

One JSON object per request on stdout, with a `level` Railway understands
(`error` for 5xx, `warn` for 4xx, so each 429 is a warning). Only method, path
(no query string), status, sizes, timings and the request ID are logged: no
headers, bodies, client address or user agent. NGINX's own `error_log` goes to
stderr at `warn` and above. Its fixed format includes the client address and
request line, so it is kept for failures only (e.g. `cache_api could not be
resolved ... client: 203.0.113.7`). That address is `$remote_addr`, the last
`X-Forwarded-For` entry: the caller for a direct request, but the frontend's
outbound address for a browser request through the frontend (the browser's
address travels in `X-Sippolusi-Client-IP`, which is not logged). The access
log's `proxy_token` field says whether a frontend token was accepted (`ok`),
sent but wrong (`mismatch`), or absent (`none`). Rate-limit rejections are logged by NGINX at `info`,
below that threshold, so a refused client's address does not reach stderr.
`POST /v1/routes` keeps bodies up to its 16 KiB limit in memory
(`client_body_buffer_size 16k`); with the 8 KiB default, each larger body was
written to a temporary file and logged as a warning with the client address.

```json
{"time":"2026-10-09T07:40:01+00:00","level":"info","message":"POST /v1/routes 200","request_id":"4b0c…","method":"POST","path":"/v1/routes","status":200,"bytes_sent":112,"duration_s":0.004,"upstream_status":"200","upstream_duration_s":"0.004"}
```

## See also

- [`docs/devops/private-networking.md`](../../docs/devops/private-networking.md): network exposure matrix
- [`docs/devops/local-railway-parity.md`](../../docs/devops/local-railway-parity.md): timeout chain used in development (43 s)
- [`docs/ti-se-12/README.md`](../../docs/ti-se-12/README.md): geocoding design behind `/v1/geocode/*`
- [`src/backend/solver/README.md`](../backend/solver/README.md): solver time budget variables
