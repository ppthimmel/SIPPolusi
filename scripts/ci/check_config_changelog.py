#!/usr/bin/env python3
"""A pull request that changes deployment configuration must also update CHANGELOG.md (TI-DO-10, issue #33).

    python3 scripts/ci/check_config_changelog.py <base-sha> <head-sha>

Since the configuration freeze of 1 December 2026 (docs/devops/freeze/README.md), no change to what is deployed may
go untracked. CI runs this on every pull request: it lists the files the pull request changes and, if any of them is
deployment configuration (CONFIG below) while CHANGELOG.md is unchanged, fails with the list. Documentation (*.md)
and tests never count as configuration.
"""
from __future__ import annotations

import re
import subprocess
import sys

CHANGELOG = "CHANGELOG.md"

# What decides how the system is deployed, as opposed to application code (covered by tests) or documentation.
CONFIG = [re.compile(p) for p in (
    r"^scripts/gcp/",                          # deploy.sh, jobs, VM startup script, monitoring, WIF, snapshot tool
    r"^\.github/workflows/deploy-gcp\.yml$",   # what CI deploys and how
    r"^\.github/workflows/ci\.yml$",           # when and from which branch it deploys (deploy-gcp job, ci-passed)
    r"^src/gateway/(?!tests/)",                # NGINX configuration and templates
    r"^src/frontend/default\.conf\.template$",  # the frontend image's own NGINX (proxy to GATEWAY_UPSTREAM)
    r"^src/observability/(?!.*/tests/)",       # Prometheus rules, Alertmanager routing, Grafana provisioning
    r"(^|/)Dockerfile[^/]*$",                  # image build configuration
    r"^docs/devops/freeze/config-snapshot\.json$",
)]
NEVER = re.compile(r"\.md$|(^|/)tests?/")


def config_files(paths: list[str]) -> list[str]:
    return sorted(p for p in paths if not NEVER.search(p) and any(c.search(p) for c in CONFIG))


def check(paths: list[str]) -> tuple[bool, list[str]]:
    """(passes, configuration files changed): passes when no configuration changed or CHANGELOG.md did too."""
    changed = config_files(paths)
    return (not changed or CHANGELOG in paths), changed


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    base, head = argv[1], argv[2]
    # --no-renames: a moved file is listed under its old and its new path, so moving configuration out of a
    # guarded folder still counts as a configuration change.
    out = subprocess.run(["git", "diff", "--name-only", "--no-renames", f"{base}...{head}"], check=True,
                         capture_output=True, text=True).stdout
    passes, changed = check([line for line in out.splitlines() if line])
    if not changed:
        print("no deployment configuration changed")
    elif passes:
        print(f"deployment configuration changed and {CHANGELOG} updated:\n  " + "\n  ".join(changed))
    else:
        print(f"::error::Deployment configuration changed without a {CHANGELOG} entry (TI-DO-10, "
              "docs/devops/freeze/README.md). Add an entry under 'Setelah pembekuan' describing the change:")
        print("  " + "\n  ".join(changed))
    return 0 if passes else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
