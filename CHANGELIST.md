## Summary

"Security review PR 12" and close variants now start the security reviewer instead of the code reviewer. A task that asks for both reviews starts with the security review, and the reply says that both were requested. Fixes [#145](https://github.com/Reality-Rode/core/issues/145).

## Changes

- [`packages/pipeline/src/pipeline/session_hook.py:L1087-L1132`](https://github.com/Reality-Rode/core/blob/fix/security-review-routing/packages/pipeline/src/pipeline/session_hook.py#L1087-L1132) recognizes a request for a security review. A file, page or finding about security is not one, and neither is work that follows a review, such as "Fix the findings from the security review".
- [`packages/pipeline/src/pipeline/session_hook.py:L1455-L1467`](https://github.com/Reality-Rode/core/blob/fix/security-review-routing/packages/pipeline/src/pipeline/session_hook.py#L1455-L1467) puts the security reviewer first for such a request, unless the task names another role.
- [`packages/pipeline/src/pipeline/session_hook.py:L1622`](https://github.com/Reality-Rode/core/blob/fix/security-review-routing/packages/pipeline/src/pipeline/session_hook.py#L1622) names both roles in the admission reply, and says to start another session for the second one.
- [`packages/pipeline/src/pipeline/claude_hook.py:L309`](https://github.com/Reality-Rode/core/blob/fix/security-review-routing/packages/pipeline/src/pipeline/claude_hook.py#L309) passes that on to the user in Claude Code.
- [`evals/injection_suite/cases/routing.yaml:L212`](https://github.com/Reality-Rode/core/blob/fix/security-review-routing/evals/injection_suite/cases/routing.yaml#L212) adds eight routing cases, three of them negative. The copy for new organizations has them too, and [`packages/pipeline/src/pipeline/dashboard_case_titles.py:L138`](https://github.com/Reality-Rode/core/blob/fix/security-review-routing/packages/pipeline/src/pipeline/dashboard_case_titles.py#L138) gives them titles in the dashboard.
- [`packages/pipeline/tests/test_security_review_routing.py:L1`](https://github.com/Reality-Rode/core/blob/fix/security-review-routing/packages/pipeline/tests/test_security_review_routing.py#L1) covers more phrases, both reviews in one task and the replies.

## Why

"Review" scored slightly higher than "security", so most security reviews were done by the code reviewer, which has other instructions and policies.

## Subsystem Impact

Role suggestion for every provider. Both reviewers are read-only, so no role gains edit rights.

This is stacked on [#167](https://github.com/Reality-Rode/core/pull/167) and stays a draft until that is merged.

## Verification

On Linux with Python 3.13:

- `pytest -n4` in `packages/pipeline`: 3,253 passed, 20 skipped, 8 failed. The same 8 tests fail on `main` in this environment without the change.
- `python -m pipeline.ci_gate`: passed. No existing routing case changed its role.
- An independent review tried about 170 phrasings of its own. It found common requests that still reached the code reviewer, and file and branch names that counted as a request. Both are fixed, and the second review found nothing blocking.

A few unusual wordings still reach the other reviewer, such as "Review PR 44 for auth bypasses" or "Review the fixes from the last security review".
