"""A request for a security review goes to the security reviewer, and other reviews do not."""
import json
from pathlib import Path
import time

import pytest

from pipeline.session_hook import SUGGESTION_THRESHOLD, admit_session, suggest_role

KNOWLEDGE = Path(__file__).resolve().parents[3] / "knowledge"
SECURITY, CODE = "role-security-reviewer", "role-reviewer"


@pytest.mark.parametrize("task", [
    "Security review PR 12",
    "security re-review",
    "Security rereview of the login PR",
    "Security-review the diff before merge",
    "Do a security review of the auth changes",
    "Can you do a quick security review of this branch?",
    "Review the security of this PR",
    "Review PR 12 for security issues",
    "Re-review PR 12 for vulnerabilities",
    "Security code review of PR 12",
    "Secure code review of the diff",
    "Security audit of auth",
    "Please perform a thorough security review of the diff",
    "Hey, can you run a security review on this branch?",
    "I'd like a security review of PR 44",
    "Let's do a security review of this PR",
    "PR 44: security review",
    "PR 44 needs a security review",
    "Redo the security review of PR 44",
    "Review PR 44 from a security perspective",
    "Review PR 44 for injection and XSS",
    "Review the PR's security",
    "Security review of src/auth/login.py",
])
def test_a_security_review_selects_the_security_reviewer(task):
    found = suggest_role(task, KNOWLEDGE)
    assert found["suggested_role"] == SECURITY and found["confidence"] >= SUGGESTION_THRESHOLD
    assert "requested_roles" not in found


@pytest.mark.parametrize("task", [
    "Review PR 12",
    "Re-review PR 12",
    "Review the changes in security.py",
    "Review the PR for security.py",
    "Review the diff of security_utils.py",
    "Code review of src/security/tokens.ts",
    "Review the security page copy",
    "Review the PR that adds the security settings page",
    "Review the password reset PR",
    "Review PR 12, not a security review",
    "Review the test for security_headers.py",
    "Review the PR for security headers",
    "Review the branch fix/security-review-routing",
    "Review the diff that changes how security reviews are routed",
    "Code review PR 44; security review was completed yesterday",
    "Act as the reviewer and check the security review page",
])
def test_an_ordinary_review_selects_the_code_reviewer(task):
    found = suggest_role(task, KNOWLEDGE)
    assert found["suggested_role"] == CODE and "requested_roles" not in found


@pytest.mark.parametrize("task", ["Fix the findings from the security review", "Implement the security review feedback",
                                  "Do the security review fixes", "The security review failed. Fix the token leak."])
def test_work_that_follows_a_security_review_is_not_a_request_for_one(task):
    assert "request:security-review" not in suggest_role(task, KNOWLEDGE)["matched_signals"]


@pytest.mark.parametrize("task", [
    "Code review and security review of PR 12",
    "Security review and code review of PR 12",
    "Review PR 12 and do a security review",
    "Do both a code review and a security review",
    "Security and code review of PR 12",
    "Code/security review of PR 44",
    "Security review PR 44 and also review the code quality",
    "Review PR 44 for bugs and security issues",
    "Please run both reviews on PR 44: code and security",
])
def test_a_request_for_both_reviews_starts_with_security_and_says_so(tmp_path, task):
    reply = admit_session("both", task, knowledge_dir=KNOWLEDGE, data_dir=tmp_path, auto_role=True)
    assert reply["role_id"] == SECURITY and reply["requested_roles"] == [SECURITY, CODE]
    assert f"Start another session for {CODE}" in reply["role_suggestion_note"]
    json.dumps(reply)


def test_a_long_task_is_quick():
    start = time.monotonic()
    for text in ("review " * 20_000, "review for " * 15_000, "security review " * 10_000, "a" * 100_000, "a/" * 50_000, "_" * 50_000):
        suggest_role(text, KNOWLEDGE)
    assert time.monotonic() - start < 20


def test_both_reviews_are_named_when_the_role_is_not_chosen_automatically(tmp_path):
    reply = admit_session("both", "Code review and security review of PR 12", knowledge_dir=KNOWLEDGE, data_dir=tmp_path)
    assert reply["role_id"] == "role-planner"
    assert SECURITY in reply["role_suggestion_note"] and CODE in reply["role_suggestion_note"]
