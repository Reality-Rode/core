"""Synthetic coordinator snapshots only. Run with unittest discovery in scripts."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from issue_ownership import replay

SCRIPT = Path(__file__).with_name("issue_ownership.py").resolve()


def issue(i, *paths, priority="P1", **extra):
    return dict(id=i, paths=list(paths), priority=priority, **extra)


def event(n, action, actor="left", branch="feat/a", i=1, **extra):
    return dict(id=n, issue=i, action=action, actor=actor, branch=branch, **extra)


def snapshot(*events):
    return dict(complete=True, coordinator="lead", writers=["left", "right"],
                issues=[issue(1, "src/", "docs/roadmap.md", "CHANGELIST.md")],
                main_commits=[], events=list(events))


CLAIM = event(1, "CLAIM")
CONFIRM = event(2, "CONFIRM", "lead")
COMPLETE = event(8, "RELEASE", "lead", disposition="complete", reason="checked merge")
ABANDON = event(9, "RELEASE", "lead", disposition="abandon", reason="work recovered")


def review(state, **changes):
    pr = dict(branch="feat/a", links=[1], files=["docs/roadmap.md"],
              verification="suite passed", state=state, commit="abc")
    return event(5, "REVIEW", pr={**pr, **changes})


def first(*events):
    return replay(snapshot(CLAIM, CONFIRM, *events))["issues"]["1"]


class OwnershipTests(unittest.TestCase):
    def test_order_authority_and_losing_withdrawal(self):
        # Both writer references can belong to the same GitHub login.
        rival = event(3, "CLAIM", "right", "feat/b")
        data = snapshot(rival, event(4, "CONFIRM", "lead", "feat/b"),
                        event(5, "WITHDRAW", "right", "feat/b"),
                        event(6, "CONFIRM"), CLAIM)
        pending = replay(data)
        self.assertEqual(pending["issues"]["1"]["state"], "pending")
        self.assertIsNone(pending["issues"]["1"]["writer"])
        data["events"].append(CONFIRM)
        self.assertEqual(replay(data)["issues"]["1"]["writer"], "left")
        self.assertEqual(first(event(3, "WITHDRAW"))["state"], "active")

    def test_first_valid_claim_and_explicit_withdrawal(self):
        data = snapshot(event(1, "CLAIM", "stranger"), event(2, "CLAIM"),
                        event(3, "WITHDRAW"), event(4, "CLAIM", "right", "feat/b"),
                        event(5, "CONFIRM", "lead", "feat/b"))
        self.assertEqual(replay(data)["issues"]["1"]["writer"], "right")

    def test_paths_reserve_before_confirmation_and_shared_files_need_reconciliation(self):
        data = snapshot(CLAIM, event(2, "CLAIM", "right", "feat/b", 2),
                        event(3, "CLAIM", "right", "feat/c", 3),
                        event(4, "CLAIM", "right", "feat/a", 4))
        data["issues"].extend([issue(2, "SRC/lib/file.py"),
                               issue(3, "src2", "docs/roadmap.md", "CHANGELIST.md"),
                               issue(4, "other"), issue(5, "docs/")])
        report = replay(data)
        self.assertEqual(report["issues"]["2"]["wait"], "overlap #1")
        self.assertEqual(report["issues"]["5"]["wait"], "overlap #1")
        self.assertEqual(report["issues"]["3"]["reconcile_with"], [1])
        self.assertEqual(report["issues"]["1"]["reconcile_with"], [3])
        self.assertEqual(report["audit"][-1]["result"], "branch already used")

    def test_transfer_requires_successor_on_original_branch(self):
        hand = event(3, "HANDOFF", to="right")
        wrong = [event(4, "ACK"), event(5, "ACK", "right", "feat/b"), event(6, "RESUME")]
        self.assertIsNone(first(hand, *wrong)["writer"])
        row = first(hand, *wrong, event(7, "ACK", "right"), event(8, "BLOCKED"))
        self.assertEqual((row["branch"], row["writer"]), ("feat/a", "right"))
        self.assertEqual(first(event(3, "HANDOFF", to="unknown"))["state"], "active")

    def test_stale_and_blocked_keep_ownership_until_resume_or_release(self):
        for action in ("BLOCKED", "STALE"):
            pause = event(3, action, "lead")
            self.assertEqual(first(pause, event(4, "RELEASE", "right"))["state"], action.lower())
            self.assertIsNone(first(pause, event(4, "CLAIM", "right", "feat/b"))["writer"])
            hand = [pause, event(4, "HANDOFF", to="right"), event(5, "ACK", "right")]
            self.assertIsNone(first(*hand)["writer"])
            self.assertEqual(first(*hand, event(6, "RESUME", "right"))["writer"], "right")
            self.assertEqual(first(pause, ABANDON)["state"], "free")
            self.assertEqual(first(pause, ABANDON, event(10, "CLAIM"))["state"], "free")

    def test_interruptions_during_transfer_survive_acknowledgement(self):
        hand = event(3, "HANDOFF", to="right")
        ack = event(6, "ACK", "right")
        for action in ("BLOCKED", "STALE"):
            pause = event(4, action, "lead")
            row = first(hand, pause, ack)
            self.assertEqual((row["state"], row["writer"]), (action.lower(), None))
            self.assertEqual(first(hand, pause, ack, event(7, "RESUME", "right"))["writer"], "right")
        for state in ("open", "merged"):
            delivery = dict(review(state), actor="lead")
            self.assertEqual(first(hand, delivery, ABANDON)["state"], "handoff")
            row = first(hand, delivery, ack)
            self.assertEqual((row["state"], row["delivery"], row["writer"]), ("review", state, None))

    def test_unknown_pr_head_cannot_leave_an_active_writer(self):
        with self.assertRaises(ValueError):
            first(review("open", branch=None))

    def test_delivery_evidence_and_merge_are_independent(self):
        data = snapshot(CLAIM, CONFIRM, review("merged"), COMPLETE)
        self.assertEqual(replay(data)["issues"]["1"]["missing"], ("merge-on-main",))
        data["main_commits"] = ["abc"]
        self.assertEqual(replay(data)["issues"]["1"]["state"], "done")
        for key, value, missing in (("links", [12], "issue-link"), ("files", [], "roadmap"),
                                    ("verification", " ", "verification")):
            data["events"][2] = review("merged", **{key: value})
            row = replay(data)["issues"]["1"]
            self.assertEqual((row["state"], row["missing"]), ("review", (missing,)))
        self.assertEqual(first(review("merged"), ABANDON)["state"], "review")
        self.assertEqual(first(review("open", branch="other"), COMPLETE)["state"], "active")

    def test_closed_unmerged_stays_unfinished(self):
        self.assertEqual(first(review("open"), ABANDON)["state"], "review")
        closed = review("closed")
        self.assertEqual(first(closed, COMPLETE)["missing"], ("closed-unmerged",))
        self.assertEqual(first(closed, event(6, "RESUME"))["writer"], "left")
        self.assertEqual(first(closed, ABANDON)["state"], "free")

    def test_recommendation_observes_dependencies_priority_and_ties(self):
        data = snapshot(CLAIM, CONFIRM)
        data["issues"].extend([issue(2, "b", priority="P0", needs=[1]),
                               issue(3, "c", priority="P0", blocked=True), issue(5, "e"),
                               issue(4, "d"), issue(6, "src/lib", priority="P0")])
        report = replay(data)
        self.assertEqual(report["next"], 4)
        self.assertEqual(report["issues"]["4"]["state"], "free")
        data["events"].extend([review("merged"), COMPLETE])
        data["main_commits"] = ["abc"]
        self.assertEqual(replay(data)["next"], 2)

    def test_retries_are_idempotent_and_conflicting_ids_fail_closed(self):
        data = snapshot(CLAIM, CONFIRM)
        expected = replay(data)
        data["events"].extend([CONFIRM.copy(), CLAIM.copy()])
        self.assertEqual(replay(data), expected)
        data["events"].append(event(1, "CLAIM", "right"))
        with self.assertRaises(ValueError):
            replay(data)

    def test_bad_paths_cannot_hide_overlap(self):
        for path in ("", "src/../lib", "src//lib", "/tmp", "c:/src", "src\\lib", "./src"):
            data = snapshot()
            data["issues"].append(issue(2, path))
            with self.assertRaises(ValueError):
                replay(data)

    def test_cli_dry_run_and_api_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            def run(payload):
                return subprocess.run([sys.executable, "-B", str(SCRIPT)], input=payload,
                                      cwd=temp, capture_output=True, text=True)

            data = snapshot(CLAIM, CONFIRM)
            for payload in ("{", '{"complete":true,"complete":false}',
                            json.dumps(dict(data, complete=False)),
                            json.dumps(dict(data, errors=["private failure"]))):
                failed = run(payload)
                self.assertEqual((failed.returncode, failed.stdout), (2, ""))
                self.assertNotIn("private", failed.stderr)
            success = run(json.dumps(data))
            self.assertEqual(success.returncode, 0, success.stderr)
            self.assertEqual(json.loads(success.stdout)["issues"]["1"]["writer"], "left")
            self.assertEqual(list(Path(temp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
