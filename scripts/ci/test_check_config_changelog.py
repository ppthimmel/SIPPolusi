"""Tests for check_config_changelog.py: python3 -m unittest discover -s scripts/ci -p 'test_*.py'."""
import unittest

from check_config_changelog import check, config_files


class ConfigChangelogTest(unittest.TestCase):
    def test_configuration_paths(self):
        self.assertEqual(config_files([
            "scripts/gcp/deploy.sh", "scripts/gcp/observability-vm/startup.sh", ".github/workflows/deploy-gcp.yml",
            "src/gateway/nginx.conf", "src/gateway/templates/default.conf.template",
            "src/observability/prometheus/rules/sippolusi.rules.yml", "src/frontend/Dockerfile",
            "docs/devops/freeze/config-snapshot.json", "src/frontend/default.conf.template", ".github/workflows/ci.yml",
        ]), sorted([
            "scripts/gcp/deploy.sh", "scripts/gcp/observability-vm/startup.sh", ".github/workflows/deploy-gcp.yml",
            "src/gateway/nginx.conf", "src/gateway/templates/default.conf.template",
            "src/observability/prometheus/rules/sippolusi.rules.yml", "src/frontend/Dockerfile",
            "docs/devops/freeze/config-snapshot.json", "src/frontend/default.conf.template", ".github/workflows/ci.yml",
        ]))

    def test_documentation_tests_and_application_code_are_not_configuration(self):
        self.assertEqual(config_files([
            "scripts/gcp/README.md", "src/gateway/README.md", "src/gateway/tests/test_routes.sh",
            "src/observability/prometheus/tests/sippolusi.rules.test.yml", "src/backend/planner/weights.py",
            "src/frontend/src/format.ts", "src/frontend/package.json", "docs/devops/freeze/release-manifest.md",
        ]), [])

    def test_configuration_change_needs_a_changelog_entry(self):
        self.assertEqual(check(["scripts/gcp/deploy.sh", "docs/x.md"]), (False, ["scripts/gcp/deploy.sh"]))
        self.assertEqual(check(["scripts/gcp/deploy.sh", "CHANGELOG.md"]), (True, ["scripts/gcp/deploy.sh"]))

    def test_a_moved_configuration_file_still_counts(self):
        # With --no-renames git lists the old path too; the old path alone is enough to require an entry.
        self.assertEqual(check(["scripts/gcp/deploy.sh", "scripts/deploy/deploy.sh"]),
                         (False, ["scripts/gcp/deploy.sh"]))

    def test_no_configuration_change_passes_without_changelog(self):
        self.assertEqual(check(["src/backend/planner/weights.py"]), (True, []))
        self.assertEqual(check([]), (True, []))


if __name__ == "__main__":
    unittest.main()
