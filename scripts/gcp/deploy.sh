#!/usr/bin/env bash
# Deploy the SIPPolusi services to Cloud Run (project sippolusi, asia-southeast2). See scripts/gcp/README.md.
# Usage: scripts/gcp/deploy.sh <registry|cache-api|gateway|frontend|data-worker|model-register|all>
#        scripts/gcp/deploy.sh app-setup   (once, by an admin: secret gateway-proxy-token)
#        scripts/gcp/deploy.sh model-training     (scheduled NO2 training job; by hand, not part of `all`)
#        scripts/gcp/deploy.sh <observability-setup|observability|observability-vm|grafana|pushgateway>
#        (by hand; not part of `all`, see below)
# Needs: gcloud signed in, images built with scripts/gcp/cloudbuild.yaml, secrets database-url,
# mlflow-backend-store-uri and earthdata-token in Secret Manager. No secret value is written here.
set -euo pipefail
# Git Bash on Windows rewrites arguments that look like Unix paths (/etc/alertmanager/... becomes
# C:/Program Files/Git/etc/...); container paths passed to Cloud Run must stay as written. Only these flags are
# exempt: gcloud's own Windows wrapper needs the conversion for its paths. No effect outside Git Bash.
export MSYS2_ARG_CONV_EXCL="--set-env-vars=;--set-secrets="

GCLOUD="${GCLOUD:-gcloud}"
PROJECT="${PROJECT:-sippolusi}"
REGION="${REGION:-asia-southeast2}"
NUMBER="${PROJECT_NUMBER:-$("$GCLOUD" projects describe "$PROJECT" --format='value(projectNumber)')}"
TAG="${IMAGE_TAG:-latest}"   # CI deploys the image built from the commit (its SHA)
IMAGES="$REGION-docker.pkg.dev/$PROJECT/sippolusi"
BUCKET="${BUCKET:-sippolusi-mlflow-$NUMBER}"
APP_SA="sippolusi-app@$PROJECT.iam.gserviceaccount.com"
REGISTRY_SA="sippolusi-registry@$PROJECT.iam.gserviceaccount.com"
OBS_SA="sippolusi-observability@$PROJECT.iam.gserviceaccount.com"
# Observability images are built by hand, tagged with the commit they come from (scripts/gcp/README.md).
OBS_TAG="${OBS_IMAGE_TAG:-}"
# Observability VM (Prometheus, Alertmanager, exporters): Container-Optimized OS, no external IP, fixed internal IP.
OBS_VM="observability-vm"
OBS_VM_IP="observability-vm-ip"           # reserved internal address, read by Grafana
OBS_VM_TYPE="${OBS_VM_TYPE:-e2-small}"     # 2 GiB; e2-micro (1 GiB) is half the price but tight for Prometheus
ZONE="${ZONE:-$REGION-a}"
ROUTER="sippolusi-router"                 # Cloud NAT: the VM pulls Docker Hub images and Alertmanager sends email
OBS_VM_TAG="sippolusi-observability-vm"   # firewall target: the VM
# Grafana's Direct VPC egress uses its own subnet, the firewall source of the VM's allow rule: Cloud Run network tags
# are not supported in ingress firewall rules, and Direct VPC egress IPs are ephemeral, so a subnet range is the only
# way to admit Grafana alone. Outside 10.128.0.0/9 (auto-mode subnets) and the Cloud SQL peering range 10.92.64.0/20.
GRAFANA_SUBNET="observability-grafana"
GRAFANA_RANGE="10.93.0.0/26"
# gateway-proxy-token version, pinned so the gateway and the frontend always hold the same token: with :latest, instances
# started after a new version would disagree, and every browser would silently share the frontend's bucket again.
# Rotation: add a version, raise this number, and deploy both services (src/gateway/README.md, "Client address").
PROXY_TOKEN_VERSION=1
# Deterministic Cloud Run URL: https://<service>-<project number>.<region>.run.app
url() { echo "https://$1-$NUMBER.$REGION.run.app"; }
# Direct VPC egress: private ranges (Cloud SQL private IP) and, through the private run.app DNS zone and
# Private Google Access, the internal-only Cloud Run services. Other traffic leaves directly to the internet.
VPC=(--network=default --subnet=default --vpc-egress=private-ranges-only)
COMMON=(--project="$PROJECT" --region="$REGION" --quiet)

registry() {
    # MLflow has no authentication: ingress internal, never public (as on Railway private networking).
    "$GCLOUD" run deploy model-registry "${COMMON[@]}" --image="$IMAGES/model-registry:$TAG" \
        --service-account="$REGISTRY_SA" --ingress=internal --allow-unauthenticated "${VPC[@]}" \
        --port=5000 --cpu=1 --memory=1Gi --min-instances=0 --max-instances=1 --timeout=600 \
        --set-secrets=MLFLOW_BACKEND_STORE_URI=mlflow-backend-store-uri:latest \
        --set-env-vars="MLFLOW_ARTIFACT_ROOT=mlflow-artifacts:/,MLFLOW_ARTIFACTS_DESTINATION=gs://$BUCKET/artifacts,ENVIRONMENT=DEV"
}

cache_api() {
    "$GCLOUD" run deploy cache-api "${COMMON[@]}" --image="$IMAGES/cache-api:$TAG" \
        --service-account="$APP_SA" --ingress=internal --allow-unauthenticated "${VPC[@]}" \
        --cpu=2 --memory=4Gi --min-instances=0 --max-instances=2 --timeout=120 --no-cpu-throttling \
        --set-secrets=DATABASE_URL=database-url:latest \
        --set-env-vars="ROUTE_SOLVER_PROVIDER=weighted,MLFLOW_TRACKING_URI=$(url model-registry),ROUTE_SOLVER_BUDGET_MS=40000,ROUTE_SOLVER_FALLBACK_TIMEOUT_MS=20000,ROUTE_SOLVER_GATEWAY_TIMEOUT_MS=43000,OSM_COMMAND_TIMEOUT_S=30,OSM_STATEMENT_TIMEOUT_MS=25000,API_GEOCODING_URL=https://photon.komoot.io,ENVIRONMENT=DEV"
}

app_setup() {
    # Idempotent; needs a project admin, once before the first deploy that uses it. gateway-proxy-token: shared by the
    # frontend and the gateway, so the gateway trusts the browser address the frontend forwards (src/gateway/README.md,
    # "Client address"). 48 random letters and digits, never printed; sippolusi-app (both services) may read it.
    if ! "$GCLOUD" secrets describe gateway-proxy-token --project="$PROJECT" >/dev/null 2>&1; then
        head -c 96 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 48 |
            "$GCLOUD" secrets create gateway-proxy-token --project="$PROJECT" --replication-policy=automatic \
                --data-file=-
    fi
    "$GCLOUD" secrets add-iam-policy-binding gateway-proxy-token --project="$PROJECT" \
        --member="serviceAccount:$APP_SA" --role=roles/secretmanager.secretAccessor --quiet >/dev/null
}

gateway() {
    "$GCLOUD" run deploy gateway "${COMMON[@]}" --image="$IMAGES/gateway:$TAG" \
        --service-account="$APP_SA" --ingress=all --allow-unauthenticated "${VPC[@]}" \
        --cpu=1 --memory=256Mi --min-instances=0 --max-instances=2 --timeout=60 \
        --set-secrets="GATEWAY_PROXY_TOKEN=gateway-proxy-token:$PROXY_TOKEN_VERSION" \
        --set-env-vars="CACHE_API_UPSTREAM=$(url cache-api):443,GATEWAY_UPSTREAM_TIMEOUT_S=43"
}

frontend() {
    "$GCLOUD" run deploy frontend "${COMMON[@]}" --image="$IMAGES/frontend:$TAG" \
        --service-account="$APP_SA" --ingress=all --allow-unauthenticated \
        --cpu=1 --memory=256Mi --min-instances=0 --max-instances=2 --timeout=60 \
        --set-secrets="GATEWAY_PROXY_TOKEN=gateway-proxy-token:$PROXY_TOKEN_VERSION" \
        --set-env-vars="GATEWAY_UPSTREAM=$(url gateway),ENVIRONMENT=DEV"
}

data_worker() {
    # One acquisition cycle per execution (image CMD: python main.py cycle); Cloud Scheduler runs it at minute 15.
    "$GCLOUD" run jobs deploy data-worker "${COMMON[@]}" --image="$IMAGES/data-worker:$TAG" \
        --service-account="$APP_SA" "${VPC[@]}" --cpu=2 --memory=4Gi --max-retries=0 --task-timeout=3000 \
        --set-secrets=DATABASE_URL=database-url:latest,EARTHDATA_TOKEN=earthdata-token:latest \
        --set-env-vars="MLFLOW_TRACKING_URI=$(url model-registry),SPATIAL_PM25_MODEL=spatial-downscaling-pm25,SPATIAL_NO2_MODEL=spatial-downscaling-no2,SPATIAL_PM25_VERSION=idw-p1-k0,SPATIAL_NO2_VERSION=production,SPATIAL_MODEL_CACHE=/tmp/model-cache,DOWNSCALE_WRITE_CACHE=1,DOWNSCALE_KEEP_WINDOWS=2,THREADS=2,OMP_NUM_THREADS=2,MKL_NUM_THREADS=2,ENVIRONMENT=DEV,SPKU_DB_SCHEMA=ground_truth,LOG_FORMAT=json,PUSHGATEWAY_URL=$(url pushgateway)"
}

model_register() {
    # TI-DO-10b job. Run: gcloud run jobs execute model-register --update-env-vars REGISTER_PREFIX=incoming/.../
    # (or PROMOTE=route:<version>); the override applies to that execution only.
    "$GCLOUD" run jobs deploy model-register "${COMMON[@]}" --image="$IMAGES/data-worker:$TAG" \
        --service-account="$APP_SA" "${VPC[@]}" --cpu=1 --memory=2Gi --max-retries=0 --task-timeout=1200 \
        --command=python --args=-m,spatial_model.training,railway-job \
        --set-env-vars="MLFLOW_TRACKING_URI=$(url model-registry)"
}

model_training() {
    # Scheduled NO2 training (spatial_model.pipeline). Not part of `all`: it is deployed by hand and run by the
    # Cloud Scheduler job model-training-monthly, which is created PAUSED (scripts/gcp/README.md, "Pelatihan terjadwal
    # NO2"). `replace` pins :latest at this moment, so run it again after a new image was deployed.
    "$GCLOUD" run jobs replace "$(dirname "$0")/jobs/model-training.yaml" --project="$PROJECT" --region="$REGION" --quiet
}

# --- Observability (issue #112): Prometheus, Alertmanager, Pushgateway, Grafana. See src/observability/README.md.
# Deployed by hand, never from `all`. Since 1 December 2026 Prometheus, Alertmanager and the two exporters run on one
# small Compute Engine VM (observability-vm) instead of an always-on Cloud Run instance: about 13k IDR a day instead of
# about 50k (docs/devops/observability-gcp.md, section 8 "Pemindahan ke VM"). Grafana and Pushgateway stay on Cloud
# Run, billed per request and scaled to zero.

observability_setup() {
    # Idempotent; needs a project admin. Service account (reads Cloud Monitoring, pulls images, writes the VM's logs),
    # Grafana admin password (random, never printed), log-based metrics in scripts/gcp/monitoring/, and the network
    # pieces of the VM: a reserved internal IP, Cloud NAT for outbound traffic, and firewall rules.
    "$GCLOUD" iam service-accounts describe "$OBS_SA" --project="$PROJECT" >/dev/null 2>&1 ||
        "$GCLOUD" iam service-accounts create sippolusi-observability --project="$PROJECT" \
            --display-name="SIPPolusi observability (Prometheus, Grafana)"
    local role
    for role in roles/monitoring.viewer roles/logging.logWriter roles/monitoring.metricWriter; do
        "$GCLOUD" projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$OBS_SA" \
            --role="$role" --condition=None --quiet >/dev/null
    done
    "$GCLOUD" artifacts repositories add-iam-policy-binding sippolusi --project="$PROJECT" --location="$REGION" \
        --member="serviceAccount:$OBS_SA" --role=roles/artifactregistry.reader --quiet >/dev/null
    if ! "$GCLOUD" secrets describe grafana-admin-password --project="$PROJECT" >/dev/null 2>&1; then
        head -c 64 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 32 |
            "$GCLOUD" secrets create grafana-admin-password --project="$PROJECT" --replication-policy=automatic \
                --data-file=-
    fi
    local secret
    for secret in grafana-admin-password alertmanager-config alertmanager-smtp-password; do
        "$GCLOUD" secrets describe "$secret" --project="$PROJECT" >/dev/null 2>&1 || continue
        "$GCLOUD" secrets add-iam-policy-binding "$secret" --project="$PROJECT" \
            --member="serviceAccount:$OBS_SA" --role=roles/secretmanager.secretAccessor --quiet >/dev/null
    done
    local file metric
    for file in "$(dirname "$0")"/monitoring/*.yaml; do
        metric="$(basename "$file" .yaml)"
        if "$GCLOUD" logging metrics describe "$metric" --project="$PROJECT" >/dev/null 2>&1; then
            "$GCLOUD" logging metrics update "$metric" --project="$PROJECT" --config-from-file="$file" --quiet
        else
            "$GCLOUD" logging metrics create "$metric" --project="$PROJECT" --config-from-file="$file" --quiet
        fi
    done
    "$GCLOUD" compute addresses describe "$OBS_VM_IP" --project="$PROJECT" --region="$REGION" >/dev/null 2>&1 ||
        "$GCLOUD" compute addresses create "$OBS_VM_IP" --project="$PROJECT" --region="$REGION" --subnet=default
    "$GCLOUD" compute routers describe "$ROUTER" --project="$PROJECT" --region="$REGION" >/dev/null 2>&1 ||
        "$GCLOUD" compute routers create "$ROUTER" --project="$PROJECT" --region="$REGION" --network=default
    "$GCLOUD" compute routers nats describe sippolusi-nat --router="$ROUTER" --project="$PROJECT" \
        --region="$REGION" >/dev/null 2>&1 ||
        "$GCLOUD" compute routers nats create sippolusi-nat --router="$ROUTER" --project="$PROJECT" \
            --region="$REGION" --auto-allocate-nat-external-ips --nat-all-subnet-ip-ranges
    # Prometheus and Alertmanager have no authentication. default-allow-internal (priority 65534) would open every port
    # of the VM to the whole VPC, including the Cache API, gateway and Data Worker through Direct VPC egress; these two
    # rules let only Grafana (its own subnet) reach 9090 and 9093 and drop everything else from inside the VPC.
    # IAP SSH (35.235.240.0/20) is outside 10.128.0.0/9 and unaffected.
    "$GCLOUD" compute networks subnets describe "$GRAFANA_SUBNET" --project="$PROJECT" --region="$REGION" \
        >/dev/null 2>&1 ||
        "$GCLOUD" compute networks subnets create "$GRAFANA_SUBNET" --project="$PROJECT" --region="$REGION" \
            --network=default --range="$GRAFANA_RANGE"
    if "$GCLOUD" compute firewall-rules describe sippolusi-observability-allow-grafana --project="$PROJECT" \
        >/dev/null 2>&1; then
        # The first version of this rule used a network tag as its source, which never matches Cloud Run traffic.
        "$GCLOUD" compute firewall-rules update sippolusi-observability-allow-grafana --project="$PROJECT" \
            --source-ranges="$GRAFANA_RANGE" --source-tags="" --rules=tcp:9090,tcp:9093
    else
        "$GCLOUD" compute firewall-rules create sippolusi-observability-allow-grafana --project="$PROJECT" \
            --network=default --direction=INGRESS --priority=900 --action=ALLOW --rules=tcp:9090,tcp:9093 \
            --source-ranges="$GRAFANA_RANGE" --target-tags="$OBS_VM_TAG"
    fi
    "$GCLOUD" compute firewall-rules describe sippolusi-observability-deny-internal --project="$PROJECT" \
        >/dev/null 2>&1 ||
        "$GCLOUD" compute firewall-rules create sippolusi-observability-deny-internal --project="$PROJECT" \
            --network=default --direction=INGRESS --priority=1000 --action=DENY --rules=all \
            --source-ranges=10.128.0.0/9 --target-tags="$OBS_VM_TAG"
}

require_obs_tag() {
    if [ -z "$OBS_TAG" ]; then
        echo "set OBS_IMAGE_TAG to the commit the observability images were built from (scripts/gcp/README.md)" >&2
        exit 2
    fi
}

obs_vm_address() {
    "$GCLOUD" compute addresses describe "$OBS_VM_IP" --project="$PROJECT" --region="$REGION" --format='value(address)'
}

pushgateway() {
    require_obs_tag
    # Holds the last push of each Data Worker cycle in memory. Internal only. No instance is kept running: Prometheus
    # scrapes it every 15 s, which keeps an instance warm and is billed per request. If Cloud Run replaces the
    # instance, at most one cycle's metrics are missing until the next push; DataWorkerMetricsMissing waits 2 h.
    # max-instances 1: two instances would each hold a different last push.
    "$GCLOUD" run deploy pushgateway "${COMMON[@]}" --image="$IMAGES/pushgateway:$OBS_TAG" \
        --service-account="$OBS_SA" --ingress=internal --allow-unauthenticated \
        --port=9091 --cpu=1 --memory=128Mi --min-instances=0 --max-instances=1 --timeout=60
}

observability_vm() {
    require_obs_tag
    # Prometheus, Alertmanager, stackdriver_exporter and blackbox_exporter (scripts/gcp/observability-vm/startup.sh).
    # CACHE_API_SCRAPE=1 also scrapes the Cache API's /metrics; that keeps the Cache API warm (cost), so use it only
    # during load tests (issue #111).
    local cache_api="" probes prefix
    if [ "${CACHE_API_SCRAPE:-0}" = 1 ]; then cache_api="$(url cache-api)"; fi
    probes="gateway=$(url gateway)/gateway-health,frontend=$(url frontend)/"
    local prefixes=(run.googleapis.com/request_count run.googleapis.com/request_latencies
                    run.googleapis.com/container/instance_count run.googleapis.com/container/cpu/utilizations
                    run.googleapis.com/container/memory/utilizations run.googleapis.com/job/completed_execution_count
                    cloudsql.googleapis.com/database/up cloudsql.googleapis.com/database/cpu/utilization
                    cloudsql.googleapis.com/database/postgresql/num_backends logging.googleapis.com/user/sippolusi_)
    local args="--google.project-ids=$PROJECT,--monitoring.aggregate-deltas,--monitoring.metrics-interval=5m"
    for prefix in "${prefixes[@]}"; do args="$args,--monitoring.metrics-prefixes=$prefix"; done
    # '@' separates the metadata entries, since the values contain commas (gcloud topic escaping).
    local metadata="^@^obs-registry=$IMAGES@obs-image-tag=$OBS_TAG@obs-pushgateway-url=$(url pushgateway)"
    metadata="$metadata@obs-cache-api-url=$cache_api@obs-probe-urls=$probes@obs-external-url=$(url observability)"
    metadata="$metadata@obs-stackdriver-args=$args@obs-retention-time=15d@obs-retention-size=2GB"
    metadata="$metadata@google-logging-enabled=true@google-monitoring-enabled=true"
    local startup="$(dirname "$0")/observability-vm/startup.sh"
    local current
    if current="$("$GCLOUD" compute instances describe "$OBS_VM" --project="$PROJECT" --zone="$ZONE" \
                  --format='value(machineType.basename())' 2>/dev/null)"; then
        # Check a new type first, before anything is written or stopped: a typo or a type the zone does not offer
        # then leaves the VM, its containers and its metadata exactly as they were.
        if [ "$current" != "$OBS_VM_TYPE" ]; then
            "$GCLOUD" compute machine-types describe "$OBS_VM_TYPE" --project="$PROJECT" --zone="$ZONE" \
                --format='value(name)' >/dev/null
        fi
        # Settings are read at boot: write them, then stop and start (a clean shutdown keeps Prometheus' data).
        # OBS_VM_TYPE also applies here: the machine type can only change while the VM is stopped.
        "$GCLOUD" compute instances add-metadata "$OBS_VM" --project="$PROJECT" --zone="$ZONE" \
            --metadata="$metadata" --metadata-from-file=startup-script="$startup"
        "$GCLOUD" compute instances add-tags "$OBS_VM" --project="$PROJECT" --zone="$ZONE" --tags="$OBS_VM_TAG"
        "$GCLOUD" compute instances stop "$OBS_VM" --project="$PROJECT" --zone="$ZONE" --quiet
        local vm=("$OBS_VM" --project="$PROJECT" --zone="$ZONE")
        if [ "$current" != "$OBS_VM_TYPE" ]; then
            # Zone capacity and CPU quota are usually enforced at start, not here, so both steps fall back to the
            # old type: monitoring must not stay down because of a machine-type change.
            if "$GCLOUD" compute instances set-machine-type "${vm[@]}" --machine-type="$OBS_VM_TYPE" &&
                "$GCLOUD" compute instances start "${vm[@]}" --quiet; then
                return 0
            fi
            echo "could not run $OBS_VM as $OBS_VM_TYPE; returning it to $current" >&2
            "$GCLOUD" compute instances set-machine-type "${vm[@]}" --machine-type="$current" || true
            "$GCLOUD" compute instances start "${vm[@]}" --quiet
            exit 1
        fi
        # Same type: one retry after a pause covers a transient start failure.
        "$GCLOUD" compute instances start "${vm[@]}" --quiet ||
            { sleep 30; "$GCLOUD" compute instances start "${vm[@]}" --quiet; }
    else
        "$GCLOUD" compute instances create "$OBS_VM" --project="$PROJECT" --zone="$ZONE" \
            --machine-type="$OBS_VM_TYPE" --image-family=cos-stable --image-project=cos-cloud \
            --boot-disk-size=10GB --boot-disk-type=pd-standard \
            --network=default --subnet=default --no-address --private-network-ip="$OBS_VM_IP" \
            --tags="$OBS_VM_TAG" --service-account="$OBS_SA" --scopes=cloud-platform \
            --shielded-secure-boot --shielded-vtpm --shielded-integrity-monitoring \
            --metadata="$metadata" --metadata-from-file=startup-script="$startup"
    fi
}

grafana() {
    require_obs_tag
    # Public ingress (login required). Billed per request and scaled to zero: dashboards and the admin user are
    # provisioned, so a new instance needs no state. Reads Prometheus and Alertmanager on the VM over the VPC, from its
    # own subnet, which is what the VM's firewall admits.
    local vm old remove=()
    vm="$(obs_vm_address)"
    # Until 1 December 2026 this service also ran Prometheus, Alertmanager and both exporters as sidecars. Remove any
    # that are left: a leftover Alertmanager still mounts alertmanager-config and would send every alert twice.
    old="$("$GCLOUD" run services describe observability --project="$PROJECT" --region="$REGION" \
           --format='value(spec.template.spec.containers[].name)' 2>/dev/null | tr ';,' '  ')" || old=""
    local name leftover=""
    for name in $old; do
        [ "$name" = grafana ] || leftover="${leftover:+$leftover,}$name"
    done
    if [ -n "$leftover" ]; then remove=(--remove-containers="$leftover"); fi
    # ${a[@]+"${a[@]}"}: an empty array under set -u is an error in bash 3.2 (macOS).
    "$GCLOUD" run deploy observability "${COMMON[@]}" ${remove[@]+"${remove[@]}"} \
        --service-account="$OBS_SA" --ingress=all --allow-unauthenticated \
        --network=default --subnet="$GRAFANA_SUBNET" --vpc-egress=private-ranges-only --clear-network-tags \
        --min-instances=0 --max-instances=1 --cpu-throttling --timeout=300 \
        --container=grafana --image="$IMAGES/grafana:$OBS_TAG" --port=3000 --cpu=1 --memory=512Mi \
        --set-secrets=GF_SECURITY_ADMIN_PASSWORD=grafana-admin-password:latest \
        --set-env-vars="GF_SECURITY_ADMIN_USER=admin,GF_SERVER_ROOT_URL=$(url observability),PROMETHEUS_URL=http://$vm:9090,ALERTMANAGER_URL=http://$vm:9093"
    old="$("$GCLOUD" run services describe observability --project="$PROJECT" --region="$REGION" \
           --format='value(spec.template.spec.containers[].name)')"
    if [ "$old" != grafana ]; then
        echo "observability still has containers other than grafana: $old" >&2
        exit 1
    fi
}

observability() {
    pushgateway
    observability_vm
    grafana
}

case "${1:-}" in
    app-setup) app_setup ;;
    registry) registry ;;
    cache-api) cache_api ;;
    gateway) gateway ;;
    frontend) frontend ;;
    data-worker) data_worker ;;
    model-register) model_register ;;
    model-training) model_training ;;
    observability-setup) observability_setup ;;
    observability) observability ;;
    observability-vm) observability_vm ;;
    grafana) grafana ;;
    pushgateway) pushgateway ;;
    all) registry; cache_api; gateway; frontend; data_worker; model_register ;;
    *) echo "usage: $0 <app-setup|registry|cache-api|gateway|frontend|data-worker|model-register|model-training|all|observability-setup|observability|observability-vm|grafana|pushgateway>" >&2
       exit 2 ;;
esac
