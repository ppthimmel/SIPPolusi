#!/bin/bash
# Startup script of the observability VM (Container-Optimized OS, scripts/gcp/deploy.sh observability-vm).
#
# Runs Prometheus, Alertmanager, stackdriver_exporter and blackbox_exporter on the host network, the same images and
# settings the Cloud Run sidecars used, with Prometheus and Alertmanager data on the boot disk so it survives restarts.
# Grafana stays on Cloud Run (service observability) and reads Prometheus and Alertmanager over the VPC. The VM has
# no external IP; firewall rules (deploy.sh observability-setup) let only Grafana reach 9090 and 9093, and the
# exporters listen on 127.0.0.1 only.
#
# It runs at every boot and reads its settings from instance metadata (obs-*), which deploy.sh writes; deploy.sh
# stops and starts the VM to apply a new image tag or target list. Secrets are read from Secret Manager into tmpfs
# (/run) and are never written to disk or printed.
set -euo pipefail

MD=http://metadata.google.internal/computeMetadata/v1
md() { curl -fsS -H 'Metadata-Flavor: Google' "$MD/$1"; }
attr() { md "instance/attributes/$1" 2>/dev/null || true; }

PROJECT="$(md project/project-id)"
REGISTRY="$(attr obs-registry)"            # <region>-docker.pkg.dev/<project>/sippolusi
TAG="$(attr obs-image-tag)"
PUSHGATEWAY_URL="$(attr obs-pushgateway-url)"
CACHE_API_URL="$(attr obs-cache-api-url)"  # empty unless CACHE_API_SCRAPE=1 (load tests only)
PROBE_URLS="$(attr obs-probe-urls)"
EXTERNAL_URL="$(attr obs-external-url)"    # Grafana, used in alert links
STACKDRIVER_ARGS="$(attr obs-stackdriver-args)"
RETENTION_TIME="$(attr obs-retention-time)"
RETENTION_SIZE="$(attr obs-retention-size)"
if [ -z "$REGISTRY" ] || [ -z "$TAG" ]; then
    echo "observability: metadata obs-registry and obs-image-tag are required" >&2
    exit 1
fi

STATE=/var/lib/sippolusi                  # stateful partition: kept across reboots
SECRETS=/run/sippolusi                    # tmpfs: gone at shutdown
mkdir -p "$STATE/prometheus" "$STATE/alertmanager" "$STATE/home" "$SECRETS/alertmanager" "$SECRETS/smtp"
chown 65534:65534 "$STATE/prometheus" "$STATE/alertmanager"   # the images run as nobody
chmod 700 "$SECRETS"
chmod 755 "$SECRETS/alertmanager" "$SECRETS/smtp"

# /root is read-only on Container-Optimized OS; docker reads its credential helper config from $HOME.
export HOME="$STATE/home"
docker-credential-gcr configure-docker --registries="${REGISTRY%%/*}" >/dev/null

token() { md instance/service-accounts/default/token | tr -d '\n ' | sed -E 's/.*"access_token":"([^"]+)".*/\1/'; }

# secret <name> <file>: latest version of a Secret Manager secret into <file>; fails when it does not exist.
# The token goes to curl on stdin (-H @-), so it never appears in a process's command line.
secret() {
    local body
    body="$(printf 'Authorization: Bearer %s\n' "$(token)" | curl -fsS -H @- \
        "https://secretmanager.googleapis.com/v1/projects/$PROJECT/secrets/$1/versions/latest:access")" || return 1
    printf '%s' "$body" | tr -d '\n ' | sed -E 's/.*"data":"([^"]+)".*/\1/' | base64 -d > "$2"
    chmod 644 "$2"
}

run() {  # run <name> <docker run arguments...>: replace the container with a fresh one
    local name="$1"; shift
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker run -d --name "$name" --network host --restart unless-stopped \
        --log-opt max-size=10m --log-opt max-file=3 "$@" >/dev/null
}

# Alertmanager: with the secret alertmanager-config, the full config (and the SMTP password it reads from a file) at
# the paths the Cloud Run deployment used; without it, the baked-in config that only shows alerts in Grafana.
alertmanager=()
rm -f "$SECRETS/alertmanager/alertmanager.yml" "$SECRETS/smtp/password"
if secret alertmanager-config "$SECRETS/alertmanager/alertmanager.yml"; then
    secret alertmanager-smtp-password "$SECRETS/smtp/password" || true
    alertmanager=(-v "$SECRETS/alertmanager:/etc/alertmanager/secret:ro" -v "$SECRETS/smtp:/etc/alertmanager/smtp:ro"
                  -e ALERTMANAGER_CONFIG=/etc/alertmanager/secret/alertmanager.yml)
fi
run alertmanager "${alertmanager[@]}" -v "$STATE/alertmanager:/alertmanager" -e EXTERNAL_URL="$EXTERNAL_URL" \
    "$REGISTRY/alertmanager:$TAG"

# Cloud Run, Cloud SQL and log-based metrics from Cloud Monitoring; arguments are comma-separated in the metadata.
IFS=',' read -r -a stackdriver_args <<< "$STACKDRIVER_ARGS"
run stackdriver docker.io/prometheuscommunity/stackdriver-exporter:v0.19.0 "${stackdriver_args[@]}" \
    --web.listen-address=127.0.0.1:9255

run blackbox docker.io/prom/blackbox-exporter:v0.29.0 --config.file=/etc/blackbox_exporter/config.yml \
    --web.listen-address=127.0.0.1:9115

run prometheus -v "$STATE/prometheus:/prometheus" \
    -e BACKEND_URL= -e CACHE_API_URL="$CACHE_API_URL" -e PUSHGATEWAY_URL="$PUSHGATEWAY_URL" \
    -e ALERTMANAGER_URL=http://localhost:9093 -e STACKDRIVER_URL=http://127.0.0.1:9255 \
    -e BLACKBOX_URL=http://127.0.0.1:9115 -e PROBE_URLS="$PROBE_URLS" \
    -e RETENTION_TIME="${RETENTION_TIME:-15d}" -e RETENTION_SIZE="${RETENTION_SIZE:-2GB}" \
    -e EXTERNAL_URL="$EXTERNAL_URL" \
    "$REGISTRY/prometheus:$TAG"

docker image prune -f >/dev/null || true
echo "observability: alertmanager, stackdriver, blackbox and prometheus started ($TAG)"
