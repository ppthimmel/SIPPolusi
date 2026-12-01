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
#
# With --alertmanager-only it repeats just the Alertmanager step: the boot run schedules that every 5 minutes (systemd
# timer sippolusi-alertmanager-retry) when Alertmanager's secrets cannot be read, until it succeeds.
set -euo pipefail
MODE=all
if [ "${1:-}" = --alertmanager-only ]; then MODE=alertmanager; fi
RETRY_UNIT=sippolusi-alertmanager-retry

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

# Container-Optimized OS drops every inbound connection except SSH in its host firewall (iptables INPUT). Open the two
# ports Grafana reads; the VPC firewall rules decide who may reach them, and the exporters stay on 127.0.0.1.
# -w waits for the xtables lock, which dockerd may hold while it sets up its own rules at boot.
for port in 9090 9093; do
    iptables -w -C INPUT -p tcp --dport "$port" -j ACCEPT 2>/dev/null ||
        iptables -w -A INPUT -p tcp --dport "$port" -j ACCEPT
done

# /root is read-only on Container-Optimized OS; docker reads its credential helper config from $HOME.
export HOME="$STATE/home"
docker-credential-gcr configure-docker --registries="${REGISTRY%%/*}" >/dev/null

token() { md instance/service-accounts/default/token | tr -d '\n ' | sed -E 's/.*"access_token":"([^"]+)".*/\1/'; }

# secret <name> <file>: latest version of a Secret Manager secret into <file>. Returns 0 when written and 2 when the
# secret (or an enabled version) does not exist, HTTP 404. Any other failure (403, 5xx, token or network not ready at
# boot) is retried with backoff and then stops the script, so a transient error never passes for "not configured".
# The token goes to curl on stdin (-H @-), so it never appears in a process's command line.
secret() {
    local out code attempt json data
    for attempt in 1 2 3 4 5 6; do
        out="$(printf 'Authorization: Bearer %s\n' "$(token 2>/dev/null)" | curl -sS -H @- -w '\n%{http_code}' \
            "https://secretmanager.googleapis.com/v1/projects/$PROJECT/secrets/$1/versions/latest:access" \
            2>/dev/null)" || out=$'\n000'
        code="${out##*$'\n'}"
        case "$code" in
            200)
                # Checked explicitly: the caller's `||` turns off set -e here, so a failed decode would pass unnoticed.
                json="$(printf '%s' "${out%$'\n'*}" | tr -d '\n ')"
                data=""
                case "$json" in *'"data":"'*) data="${json#*\"data\":\"}"; data="${data%%\"*}" ;; esac
                if [ -n "$data" ] && printf '%s' "$data" | base64 -d > "$2" 2>/dev/null && [ -s "$2" ]; then
                    chmod 644 "$2"
                    return 0
                fi
                rm -f "$2"
                echo "observability: secret $1: the response could not be decoded" >&2
                return 1 ;;
            404) return 2 ;;
        esac
        echo "observability: reading secret $1 returned HTTP $code (attempt $attempt of 6)" >&2
        sleep $((attempt * 5))
    done
    return 1
}

run() {  # run <name> <docker run arguments...>: replace the container with a fresh one
    local name="$1"; shift
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker run -d --name "$name" --network host --restart unless-stopped \
        --log-opt max-size=10m --log-opt max-file=3 "$@" >/dev/null
}

# start_alertmanager: 0 when Alertmanager runs, 1 (reason on stderr) when it was not started. With the secret
# alertmanager-config: the full config, and the SMTP password it reads from a file, at the paths the Cloud Run
# deployment used. Only when that secret does not exist (404): the baked-in config that shows alerts in Grafana only.
# A config without its SMTP password, or a secret that cannot be read, starts nothing (no silent fallback).
start_alertmanager() {
    local status=0 smtp=0 args=()
    rm -f "$SECRETS/alertmanager/alertmanager.yml" "$SECRETS/smtp/password"
    secret alertmanager-config "$SECRETS/alertmanager/alertmanager.yml" || status=$?
    case "$status" in
        0)
            secret alertmanager-smtp-password "$SECRETS/smtp/password" || smtp=$?
            case "$smtp" in
                0) ;;
                2) echo "observability: alertmanager-config exists but alertmanager-smtp-password does not" >&2
                   return 1 ;;
                *) echo "observability: secret alertmanager-smtp-password could not be read" >&2
                   return 1 ;;
            esac
            args=(-v "$SECRETS/alertmanager:/etc/alertmanager/secret:ro" -v "$SECRETS/smtp:/etc/alertmanager/smtp:ro"
                  -e ALERTMANAGER_CONFIG=/etc/alertmanager/secret/alertmanager.yml) ;;
        2) echo "observability: no secret alertmanager-config; alerts are shown in Grafana only" >&2 ;;
        *) echo "observability: secret alertmanager-config could not be read" >&2
           return 1 ;;
    esac
    run alertmanager "${args[@]}" -v "$STATE/alertmanager:/alertmanager" -e EXTERNAL_URL="$EXTERNAL_URL" \
        "$REGISTRY/alertmanager:$TAG" || return 1
}

if [ "$MODE" = all ]; then
    # Kept for the retry timer: the metadata runner deletes its copy of this script when it finishes.
    install -m 600 "$0" "$STATE/startup.sh"
    # A rerun in the same boot (google_metadata_script_runner startup by hand) first stops a retry that may be mid-
    # attempt, so the two runs never replace the Alertmanager container at once and the unit name is free again.
    systemctl stop "$RETRY_UNIT.timer" "$RETRY_UNIT.service" >/dev/null 2>&1 || true
    systemctl reset-failed "$RETRY_UNIT.timer" "$RETRY_UNIT.service" >/dev/null 2>&1 || true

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
fi

# Alertmanager last, so that if it cannot start the rest still runs and the failure is visible: Grafana and Prometheus
# show Alertmanager down (up{job="alertmanager"} 0), and the reason is in the boot log. The boot run then retries this
# step every 5 minutes until it succeeds, e.g. after a host-maintenance restart while Secret Manager is unreachable.
# Manual recovery: scripts/gcp/deploy.sh observability-vm (restarts the VM).
if start_alertmanager; then
    systemctl stop "$RETRY_UNIT.timer" >/dev/null 2>&1 || true
else
    docker rm -f alertmanager >/dev/null 2>&1 || true
    if [ "$MODE" = all ]; then
        systemd-run --unit="$RETRY_UNIT" --on-active=5min --on-unit-inactive=5min \
            /bin/bash "$STATE/startup.sh" --alertmanager-only >/dev/null
        echo "observability: Alertmanager not started; retrying every 5 minutes ($RETRY_UNIT.timer)" >&2
    fi
    exit 1
fi

if [ "$MODE" = all ]; then
    docker image prune -f >/dev/null || true
    echo "observability: stackdriver, blackbox, prometheus and alertmanager started ($TAG)"
else
    echo "observability: alertmanager started on retry ($TAG)"
fi
