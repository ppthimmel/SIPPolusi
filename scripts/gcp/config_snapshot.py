#!/usr/bin/env python3
"""Redacted snapshot of the live Google Cloud configuration, and a drift check against it (TI-DO-10, issue #33).

    python3 scripts/gcp/config_snapshot.py --write docs/devops/freeze/config-snapshot.json
    python3 scripts/gcp/config_snapshot.py --check docs/devops/freeze/config-snapshot.json

--write records what is running: every Cloud Run service and job (image tag and digest, revision, resources,
scaling, network, plain environment variables, secret references), Cloud Scheduler, Cloud SQL, the observability VM,
the VPC (subnets, firewall rules, Cloud NAT, reserved addresses, private DNS), Secret Manager (names and version
states), service accounts and their project roles, buckets, Artifact Registry, log-based metrics and the GitHub
workload identity provider. --check reads the same and prints every difference from the committed snapshot
(docs/devops/freeze/README.md). Exit codes: 0 no drift (or written), 1 drift, 2 the run itself failed (gcloud error,
expired login, missing permission, or a value that looks like a secret).

Read-only: it only runs gcloud describe/list commands and needs a viewer-level account. Secret values are never read.
Environment variables that come from Secret Manager are recorded as references; plain values are kept, because the
deploy script sets no secret as a plain variable. Before writing or comparing, every string is scanned for credential
patterns, and a match stops the script without writing anything. Only service accounts appear in IAM; user accounts
are left out.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys

# On Windows the Cloud SDK installs gcloud.cmd, which subprocess finds only through its full path.
GCLOUD = shutil.which("gcloud") or "gcloud"
PROJECT = "sippolusi"
REGION = "asia-southeast2"
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
STARTUP_SCRIPT = REPO_ROOT / "scripts/gcp/observability-vm/startup.sh"

# Credentials that must never reach the snapshot. A URL with a password, Google/AWS/GitHub tokens, private keys.
CREDENTIAL = re.compile(
    r"://[^/\s:@]+:[^/\s@]+@|ya29\.[0-9A-Za-z_-]+|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|gh[pousr]_[0-9A-Za-z]{30,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[abpr]-[0-9A-Za-z-]+")
SECRET_NAME = re.compile(r"(?i)(password|passwd|secret|token|api[_-]?key|private[_-]?key|credential)")


class SnapshotError(Exception):
    """The run failed: exit code 2, never mistaken for drift (1)."""


def gcloud(*args: str) -> object:
    cmd = [GCLOUD, *args, f"--project={PROJECT}", "--format=json", "--quiet"]
    out = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
    return json.loads(out or "null")


def short(url: str | None) -> str | None:
    return url.rsplit("/", 1)[-1] if url else url


def image_digest(image: str) -> str | None:
    """sha256 digest an Artifact Registry tag points to now (images pulled from Docker Hub keep their tag)."""
    if "-docker.pkg.dev/" not in image or "@sha256:" in image:
        return image.split("@", 1)[1] if "@sha256:" in image else None
    try:
        info = gcloud("artifacts", "docker", "images", "describe", image)
    except subprocess.CalledProcessError:
        return None
    return (info or {}).get("image_summary", {}).get("digest")


def env_entries(container: dict) -> tuple[dict, dict]:
    plain, secrets = {}, {}
    for e in container.get("env", []):
        ref = e.get("valueFrom", {}).get("secretKeyRef")
        if ref:
            secrets[e["name"]] = f"secret:{ref.get('name')}:{ref.get('key', 'latest')}"
        elif SECRET_NAME.search(e["name"]):
            raise SnapshotError(f"plain environment variable with a secret-like name: {e['name']} (not recorded)")
        else:
            plain[e["name"]] = e.get("value", "")
    return plain, secrets


def volume(v: dict) -> str:
    """name:kind:source of a Cloud Run volume (secret name, or Cloud Storage bucket)."""
    if "secret" in v:
        return f"{v.get('name')}:secret:{v['secret'].get('secretName')}"
    if "csi" in v:
        return f"{v.get('name')}:gcs:{v['csi'].get('volumeAttributes', {}).get('bucketName', '')}"
    if "emptyDir" in v:
        return f"{v.get('name')}:emptyDir"
    return f"{v.get('name')}:other"


def container_view(c: dict, digests: dict) -> dict:
    plain, secrets = env_entries(c)
    limits = c.get("resources", {}).get("limits", {})
    if c["image"] not in digests:
        digests[c["image"]] = image_digest(c["image"])
    view = {
        "name": c.get("name"),
        "image": c["image"],
        "image_digest": digests[c["image"]],
        "cpu": limits.get("cpu"),
        "memory": limits.get("memory"),
        "ports": [p.get("containerPort") for p in c.get("ports", [])],
        "command": c.get("command"),
        "args": c.get("args"),
        "env": dict(sorted(plain.items())),
        "secret_env": dict(sorted(secrets.items())),
        "volume_mounts": sorted(f"{m.get('mountPath')}={m.get('name')}" for m in c.get("volumeMounts", [])),
    }
    return {k: v for k, v in view.items() if v not in (None, [], {})}


ANNOTATIONS = ("autoscaling.knative.dev/minScale", "autoscaling.knative.dev/maxScale", "run.googleapis.com/cpu-throttling",
               "run.googleapis.com/startup-cpu-boost", "run.googleapis.com/network-interfaces",
               "run.googleapis.com/vpc-access-egress", "run.googleapis.com/execution-environment")


def run_services(digests: dict) -> dict:
    out = {}
    for s in gcloud("run", "services", "list", f"--region={REGION}"):
        t = s["spec"]["template"]
        ann = t["metadata"].get("annotations", {})
        out[s["metadata"]["name"]] = {
            "revision": s["status"].get("latestReadyRevisionName"),
            "ingress": s["metadata"].get("annotations", {}).get("run.googleapis.com/ingress"),
            "service_account": t["spec"].get("serviceAccountName"),
            "concurrency": t["spec"].get("containerConcurrency"),
            "timeout_s": t["spec"].get("timeoutSeconds"),
            "annotations": {k: ann[k] for k in ANNOTATIONS if k in ann},
            "volumes": sorted(volume(v) for v in t["spec"].get("volumes", [])),
            "containers": [container_view(c, digests) for c in t["spec"]["containers"]],
        }
    return dict(sorted(out.items()))


def run_jobs(digests: dict) -> dict:
    out = {}
    for j in gcloud("run", "jobs", "list", f"--region={REGION}"):
        tmpl = j["spec"]["template"]
        task = tmpl["spec"]["template"]["spec"]
        ann = tmpl["metadata"].get("annotations", {})
        out[j["metadata"]["name"]] = {
            "service_account": task.get("serviceAccountName"),
            "task_count": tmpl["spec"].get("taskCount"),
            "max_retries": task.get("maxRetries"),
            "timeout_s": task.get("timeoutSeconds"),
            "annotations": {k: ann[k] for k in ANNOTATIONS if k in ann},
            "volumes": sorted(volume(v) for v in task.get("volumes", [])),
            "containers": [container_view(c, digests) for c in task["containers"]],
        }
    return dict(sorted(out.items()))


def scheduler() -> dict:
    out = {}
    for s in gcloud("scheduler", "jobs", "list", f"--location={REGION}"):
        target = s.get("httpTarget", {})
        out[short(s["name"])] = {
            "schedule": s.get("schedule"), "time_zone": s.get("timeZone"), "state": s.get("state"),
            "attempt_deadline": s.get("attemptDeadline"), "uri": target.get("uri"), "method": target.get("httpMethod"),
            "auth_service_account": (target.get("oauthToken") or target.get("oidcToken") or {}).get("serviceAccountEmail"),
        }
    return out


def cloud_sql() -> dict:
    out = {}
    for i in gcloud("sql", "instances", "list"):
        st = i["settings"]
        ip = st.get("ipConfiguration", {})
        backup = st.get("backupConfiguration", {})
        out[i["name"]] = {
            "database_version": i.get("databaseVersion"), "region": i.get("region"), "tier": st.get("tier"),
            "edition": st.get("edition"), "availability": st.get("availabilityType"),
            "activation_policy": st.get("activationPolicy"), "disk_gb": st.get("dataDiskSizeGb"),
            "disk_type": st.get("dataDiskType"), "disk_autoresize": st.get("storageAutoResize"),
            "public_ip": ip.get("ipv4Enabled"), "private_network": short(ip.get("privateNetwork")),
            "backups_enabled": backup.get("enabled"), "point_in_time_recovery": backup.get("pointInTimeRecoveryEnabled"),
            "database_flags": {f["name"]: f["value"] for f in st.get("databaseFlags", [])},
            "maintenance_window": st.get("maintenanceWindow"), "deletion_protection": st.get("deletionProtectionEnabled"),
        }
    return out


def compute() -> dict:
    out = {}
    script_sha = hashlib.sha256(STARTUP_SCRIPT.read_bytes()).hexdigest() if STARTUP_SCRIPT.exists() else None
    for vm in gcloud("compute", "instances", "list"):
        meta = {}
        for item in vm.get("metadata", {}).get("items", []):
            if item["key"] == "startup-script":
                sha = hashlib.sha256(item["value"].encode()).hexdigest()
                meta["startup-script"] = {"sha256": sha, "matches": "scripts/gcp/observability-vm/startup.sh"
                                          if sha == script_sha else "differs from scripts/gcp/observability-vm/startup.sh"}
            elif SECRET_NAME.search(item["key"]):
                raise SnapshotError(f"instance metadata key with a secret-like name: {item['key']} (not recorded)")
            else:
                meta[item["key"]] = item["value"]
        boot = next((d for d in vm.get("disks", []) if d.get("boot")), {})
        disk = gcloud("compute", "disks", "describe", short(boot.get("source")), f"--zone={short(vm.get('zone'))}") \
            if boot.get("source") else {}
        out[vm["name"]] = {
            "zone": short(vm.get("zone")), "machine_type": short(vm.get("machineType")),
            "boot_image": short(disk.get("sourceImage")), "boot_disk_type": short(disk.get("type")),
            "boot_disk_gb": boot.get("diskSizeGb"),
            "tags": sorted(vm.get("tags", {}).get("items", [])),
            "network_ip": vm["networkInterfaces"][0].get("networkIP"),
            "external_ip": bool(vm["networkInterfaces"][0].get("accessConfigs")),
            "service_account": (vm.get("serviceAccounts") or [{}])[0].get("email"),
            "scopes": sorted((vm.get("serviceAccounts") or [{}])[0].get("scopes", [])),
            "shielded": vm.get("shieldedInstanceConfig"),
            "metadata": dict(sorted(meta.items())),
        }
    return out


def network() -> dict:
    subnets = {s["name"]: {"region": short(s.get("region")), "range": s.get("ipCidrRange"),
                           "private_google_access": s.get("privateIpGoogleAccess")}
               for s in gcloud("compute", "networks", "subnets", "list", f"--regions={REGION}")}
    firewall = {f["name"]: {k: v for k, v in {
        "direction": f.get("direction"), "priority": f.get("priority"), "disabled": f.get("disabled"),
        "allowed": f.get("allowed"), "denied": f.get("denied"), "source_ranges": f.get("sourceRanges"),
        "source_tags": f.get("sourceTags"), "target_tags": f.get("targetTags")}.items() if v is not None}
        for f in gcloud("compute", "firewall-rules", "list")}
    routers = {}
    for r in gcloud("compute", "routers", "list"):
        routers[r["name"]] = {"region": short(r.get("region")), "nats": [
            {"name": n.get("name"), "ip_allocation": n.get("natIpAllocateOption"),
             "source_ranges": n.get("sourceSubnetworkIpRangesToNat")} for n in r.get("nats", [])]}
    # Cloud Run reserves SERVERLESS blocks per revision and Cloud NAT allocates NAT_AUTO IPs by itself; both change
    # without anyone changing the configuration, so they are left out.
    addresses = {a["name"]: {"type": a.get("addressType"), "address": a.get("address"), "purpose": a.get("purpose"),
                             "prefix_length": a.get("prefixLength")} for a in gcloud("compute", "addresses", "list")
                 if a.get("purpose") not in ("SERVERLESS", "NAT_AUTO")}
    zones = {}
    for z in gcloud("dns", "managed-zones", "list"):
        records = gcloud("dns", "record-sets", "list", f"--zone={z['name']}")
        zones[z["name"]] = {"dns_name": z.get("dnsName"), "visibility": z.get("visibility"),
                            "records": sorted(f"{r['name']} {r['type']} {' '.join(r.get('rrdatas', []))}"
                                              for r in records if r["type"] not in ("SOA", "NS"))}
    return {"subnets": subnets, "firewall_rules": dict(sorted(firewall.items())), "routers": routers,
            "addresses": dict(sorted(addresses.items())), "dns_zones": zones}


def secrets() -> dict:
    out = {}
    for s in gcloud("secrets", "list"):
        name = short(s["name"])
        versions = gcloud("secrets", "versions", "list", name)
        out[name] = {"replication": list(s.get("replication", {}).keys()),
                     "versions": {short(v["name"]): v.get("state") for v in versions}}
    return dict(sorted(out.items()))


def iam() -> dict:
    accounts = {a["email"]: {"display_name": a.get("displayName"), "disabled": a.get("disabled", False)}
                for a in gcloud("iam", "service-accounts", "list")}
    policy = gcloud("projects", "get-iam-policy", PROJECT)
    for binding in policy.get("bindings", []):
        for member in binding.get("members", []):
            email = member.split(":", 1)[-1]
            if member.startswith("serviceAccount:") and email in accounts:
                accounts[email].setdefault("project_roles", []).append(binding["role"])
    for a in accounts.values():
        a["project_roles"] = sorted(a.get("project_roles", []))
    return dict(sorted(accounts.items()))


def storage() -> dict:
    out = {}
    for b in gcloud("storage", "buckets", "list"):
        out[b["name"]] = {"location": b.get("location"), "storage_class": b.get("default_storage_class"),
                          "uniform_access": b.get("uniform_bucket_level_access"),
                          "public_access_prevention": b.get("public_access_prevention"),
                          "versioning": b.get("versioning_enabled"), "lifecycle": b.get("lifecycle_config")}
    return out


def artifact_registry() -> dict:
    return {short(r["name"]): {"format": r.get("format"), "cleanup_policies": r.get("cleanupPolicies")}
            for r in gcloud("artifacts", "repositories", "list", f"--location={REGION}")}


def log_metrics() -> dict:
    return {m["name"]: {"filter": m.get("filter"), "value_extractor": m.get("valueExtractor")}
            for m in gcloud("logging", "metrics", "list")}


def workload_identity() -> dict:
    out = {}
    for pool in gcloud("iam", "workload-identity-pools", "list", "--location=global"):
        pid = short(pool["name"])
        for p in gcloud("iam", "workload-identity-pools", "providers", "list", f"--workload-identity-pool={pid}",
                        "--location=global"):
            out[f"{pid}/{short(p['name'])}"] = {"state": p.get("state"), "issuer": p.get("oidc", {}).get("issuerUri"),
                                                "attribute_condition": p.get("attributeCondition")}
    return out


def snapshot() -> dict:
    digests: dict = {}
    return {
        "project": PROJECT, "region": REGION,
        "cloud_run_services": run_services(digests), "cloud_run_jobs": run_jobs(digests),
        "cloud_scheduler": scheduler(), "cloud_sql": cloud_sql(), "compute_instances": compute(),
        "network": network(), "secret_manager": secrets(), "service_accounts": iam(), "storage_buckets": storage(),
        "artifact_registry": artifact_registry(), "log_based_metrics": log_metrics(),
        "workload_identity": workload_identity(),
    }


def assert_redacted(data: dict) -> None:
    text = json.dumps(data)
    match = CREDENTIAL.search(text)
    if match:
        raise SnapshotError("credential-like value found in the snapshot; nothing written (pattern at offset "
                            f"{match.start()})")


def diff(old, new, path: str = "") -> list[str]:
    if isinstance(old, dict) and isinstance(new, dict):
        lines = []
        for key in sorted(set(old) | set(new)):
            sub = f"{path}.{key}" if path else str(key)
            if key not in new:
                lines.append(f"- {sub} (removed)")
            elif key not in old:
                lines.append(f"+ {sub} = {json.dumps(new[key])[:200]}")
            else:
                lines += diff(old[key], new[key], sub)
        return lines
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new) and any(
            isinstance(x, (dict, list)) for x in old + new):
        return [line for i, (a, b) in enumerate(zip(old, new)) for line in diff(a, b, f"{path}[{i}]")]
    if old != new:
        return [f"~ {path}: {json.dumps(old)[:200]} -> {json.dumps(new)[:200]}"]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", metavar="FILE", help="write the redacted snapshot of the live configuration")
    mode.add_argument("--check", metavar="FILE", help="compare the live configuration with a committed snapshot")
    args = parser.parse_args()
    try:
        return run(args)
    except subprocess.CalledProcessError as exc:
        print(f"gcloud failed ({' '.join(exc.cmd[1:4])} ...): {(exc.stderr or '').strip()[:500]}", file=sys.stderr)
    except (SnapshotError, OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
        # OSError: gcloud not installed or not on PATH, a snapshot path that does not exist or cannot be written.
        # ValueError (json.JSONDecodeError), KeyError, AttributeError, TypeError: a broken snapshot file (or one that is
        # not a JSON object), or gcloud output of an unexpected shape.
        print(f"snapshot failed: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 2


def run(args) -> int:
    committed = None
    if args.check:  # read first, so a mistyped path fails before the minute of gcloud calls
        committed = json.loads(pathlib.Path(args.check).read_text(encoding="utf-8"))
        committed = {k: v for k, v in committed.items() if k not in ("generated_at", "generator")}
    live = snapshot()
    assert_redacted(live)
    if args.write:
        doc = {"generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "generator": "scripts/gcp/config_snapshot.py", **live}
        # UTF-8 and \n on every platform: Windows would otherwise write cp1252 and CRLF, and read it back as drift.
        with open(args.write, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
        print(f"written {args.write}")
        return 0
    changes = diff(committed, live)
    if not changes:
        print("no drift: the live configuration matches", args.check)
        return 0
    print(f"{len(changes)} difference(s) from {args.check}:")
    print("\n".join(changes))
    return 1

if __name__ == "__main__":
    sys.exit(main())
