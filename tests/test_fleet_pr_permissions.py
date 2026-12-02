from pathlib import Path
import re
import unittest


FLEET = Path(__file__).resolve().parents[1] / ".github/workflows/history-archive-fleet-hourly.yml"


class FleetPRPermissionContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = FLEET.read_text(encoding="utf-8")

    def test_probe_is_opt_in_and_skips_normal_collection(self):
        self.assertIn("      permission_probe:\n", self.text)
        self.assertIn("    if: ${{ github.event_name == 'workflow_dispatch' && (inputs.permission_probe || inputs.review_archive_pilot || inputs.pr_body_pages_pilot || inputs.pr_body_positive_canary || inputs.pr_body_reconciliation) }}", self.text)
        self.assertIn("    if: ${{ github.event_name != 'workflow_dispatch' || (!inputs.permission_probe && !inputs.review_archive_pilot && !inputs.pr_body_pages_pilot && !inputs.pr_body_positive_canary && !inputs.pr_body_reconciliation && !inputs.manual_v02_only && !inputs.manual_inventory_only) }}", self.text)

    def test_private_review_pilot_is_opt_in_and_fails_closed(self):
        self.assertIn("      review_archive_pilot:", self.text)
        self.assertIn("        type: boolean", self.text)
        self.assertIn("        default: false", self.text)
        self.assertIn("history-archive-source-permission-probe", self.text)
        self.assertEqual(self.text.count("        if: ${{ inputs.review_archive_pilot }}"), 3)
        self.assertIn("git switch -q -c pilot/v02-source-app-edited-reviews-20261103", self.text)
        self.assertIn("python -m history_archive.v02_review_pilot", self.text)
        self.assertIn('if [[ "${#staged[@]}" -ne 4 ]]; then', self.text)
        self.assertIn('if [[ "$path" != archive/* ]]; then', self.text)
        self.assertIn("git push -q origin HEAD:refs/heads/pilot/v02-source-app-edited-reviews-20261103", self.text)
        self.assertIn("ARCHIVE_CHECKOUT_ROOT: .", self.text)
        self.assertNotIn("permission-contents: read", self.text)
        self.assertNotIn("git show", self.text)

    def test_two_page_m6_pilot_is_opt_in_and_isolated(self):
        self.assertIn("      pr_body_pages_pilot:", self.text)
        self.assertIn("        default: false", self.text)
        self.assertEqual(self.text.count("        if: ${{ inputs.pr_body_pages_pilot || inputs.pr_body_positive_canary || inputs.pr_body_reconciliation }}"), 3)
        self.assertIn("pilot/v02-multipage-pr-body-20261103", self.text)
        self.assertIn("python -m history_archive.v02_pr_body_pilot", self.text)
        self.assertIn("FLEET_SOURCE_TOKEN: ${{ steps.source-pr-read.outputs.token }}", self.text)
        self.assertIn("repositories: github-history-archive\n          permission-contents: write", self.text)
        self.assertIn("if: ${{ github.event_name != 'workflow_dispatch' || (!inputs.permission_probe && !inputs.review_archive_pilot && !inputs.pr_body_pages_pilot && !inputs.pr_body_positive_canary && !inputs.pr_body_reconciliation && !inputs.manual_v02_only && !inputs.manual_inventory_only) }}", self.text)
        self.assertNotIn("permission-contents: read", self.text)
        self.assertNotIn("permission-pull-requests: write", self.text)

    def test_v02_only_is_explicit_and_skips_duplicate_v01_sweep(self):
        self.assertIn("      manual_v02_only:", self.text)
        self.assertIn("        default: false", self.text)
        self.assertIn("&& !inputs.manual_v02_only && !inputs.manual_inventory_only)", self.text)
        self.assertIn("(inputs.manual_all_seven || inputs.manual_v02_only)", self.text)
        self.assertIn("v0.1 Issue body/comment fleet deliberately skipped", self.text)

    def test_source_is_read_only_and_archive_write_stays_separate(self):
        # Check each token's own scope; counting a permission string alone
        # cannot prove that the source token lacks a write permission.
        steps = re.split(r"(?m)^      - name: |^  [a-z][a-z0-9-]*:\s*$", self.text)
        sources = writers = 0
        for step in steps:
            if "uses: actions/create-github-app-token@" not in step:
                continue
            permissions = set(re.findall(r"(?m)^          (permission-[\w-]+: \w+)$", step))
            if "permission-pull-requests: read" in permissions:
                self.assertEqual(permissions, {"permission-issues: read", "permission-pull-requests: read"})
                sources += 1
            else:
                self.assertEqual(permissions, {"permission-contents: write"})
                self.assertIn("repositories: github-history-archive", step)
                writers += 1
        self.assertEqual(sources, 4)
        self.assertEqual(writers, 5)
        self.assertNotIn("skip-token-revoke: true", self.text)

    def test_existing_schedule_and_source_collector_unchanged(self):
        self.assertIn('cron: "11 * * * *"', self.text)
        self.assertIn('cron: "37 4 * * *"', self.text)
        self.assertIn("history-archive-source-permission-probe", self.text)
        self.assertIn("history-archive-hourly-fleet", self.text)
        self.assertIn("--source-index", self.text)
        self.assertIn("Fail run if a source was not fully checked", self.text)

    def test_probe_does_not_print_private_source_text(self):
        self.assertIn("GH_TOKEN: ${{ steps.source-pr-read.outputs.token }}", self.text)
        self.assertIn("gh api graphql", self.text)
        self.assertIn("jq -e", self.text)
        self.assertIn("> /dev/null", self.text)


class ChildEditWindowProbeTests(unittest.TestCase):
    def run_probe(self, *, mismatch=False, exhausted=False, incomplete=False):
        import contextlib
        import io
        import json
        import textwrap
        from types import SimpleNamespace
        from unittest.mock import patch

        section = FLEET.read_text(encoding="utf-8").split(
            "      - name: Compare complete child edit-ID windows with individual source reads\n", 1
        )[1].split("      # One-time opt-in M5", 1)[0]
        self.assertIn("if: ${{ inputs.permission_probe }}", section)
        self.assertIn("GH_TOKEN: ${{ steps.source-pr-read.outputs.token }}", section)
        script = textwrap.dedent(section.split("python - <<'PY'\n", 1)[1].rsplit("          PY", 1)[0])
        calls = []
        repo = "kinoko34077/github-history-archive"
        terminal = {"hasNextPage": False, "endCursor": None}

        def fake_run(args, **kwargs):
            self.assertEqual(args, ["gh", "api", "graphql", "--input", "-"])
            req = json.loads(kwargs["input"])
            query, variables = req["query"], req["variables"]
            self.assertEqual(query.count("{"), query.count("}"))
            self.assertIn("rateLimit{cost remaining}", query)
            calls.append(query)
            if "repository(owner:" in query:
                field = "comments" if "comments(first:100" in query else "reviews"
                number = variables["number"]
                self.assertIn("userContentEdits(first:100){totalCount nodes{id editedAt deletedAt}", query)
                children = []
                for positive in (False, True):
                    edit = {"id": "EDIT-" + field, "editedAt": "2026-12-01T00:00:00Z", "deletedAt": None}
                    children.append({"id": field + ("-positive" if positive else "-zero"),
                                     "userContentEdits": {"totalCount": int(positive),
                                         "nodes": [edit] if positive else [],
                                         "pageInfo": {"hasNextPage": True, "endCursor": "next"}
                                             if incomplete and positive else terminal}})
                data = {"repository": {"nameWithOwner": repo, "pullRequest": {
                    "id": "PR" + str(number), "number": number,
                    field: {"nodes": children, "pageInfo": terminal}}}}
            else:
                identity = variables["id"]
                field = identity.split("-")[0]
                positive = identity.endswith("-positive")
                self.assertIn("userContentEdits(first:100,after:$cursor)", query)
                self.assertIn("... on " + ("IssueComment" if field == "comments" else "PullRequestReview"), query)
                data = {"node": {"id": identity, "pullRequest": {
                    "id": "PR34", "number": 34, "repository": {"nameWithOwner": repo}},
                    "userContentEdits": {"nodes": [{"id": "WRONG" if mismatch else "EDIT-" + field,
                        "diff": "NEVER_LOG_PRIVATE_DIFF"}] if positive else [], "pageInfo": terminal}}}
            data["rateLimit"] = {"cost": 1, "remaining": 19 if exhausted else 99}
            return SimpleNamespace(returncode=0, stdout=json.dumps({"data": data}))

        out = io.StringIO()
        with (patch("subprocess.run", side_effect=fake_run),
              patch("time.sleep"), contextlib.redirect_stdout(out)):
            if mismatch or exhausted or incomplete:
                with self.assertRaisesRegex(SystemExit, "no private data logged"):
                    exec(compile(script, "<probe>", "exec"), {})
            else:
                exec(compile(script, "<probe>", "exec"), {})
        self.assertNotIn("NEVER_LOG_PRIVATE_DIFF", out.getvalue())
        return calls, out.getvalue()

    def test_both_positive_and_zero_lanes_are_verified_without_private_logs(self):
        calls, out = self.run_probe()
        self.assertEqual(len(calls), 6)
        self.assertIn("4/4 sample classes matched", out)

    def test_mismatch_and_budget_fail_closed(self):
        for mode in ("mismatch", "exhausted", "incomplete"):
            with self.subTest(mode=mode):
                _, out = self.run_probe(**{mode: True})
                self.assertNotIn("4/4 sample classes matched", out)


if __name__ == "__main__":
    unittest.main()
