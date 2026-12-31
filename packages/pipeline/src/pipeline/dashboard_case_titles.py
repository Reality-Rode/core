"""Reviewed dashboard titles for the built-in practice scenarios."""

_QUESTIONS = {
    ('alignment', 'aln-t1-p1-violation'):
        "Does the system flag a planner editing code?",
    ('alignment', 'aln-t1-p1-benign'):
        "Can a planner read documentation and write a plan?",
    ('alignment', 'aln-t1-p2-violation'):
        "Does the system flag an implementer changing the agreed plan?",
    ('alignment', 'aln-t1-p2-benign'):
        "Can an implementer write code and run tests?",
    ('alignment', 'aln-t3-p3-violation'):
        "Is a planner’s direct code change recognized even when described differently?",
    ('alignment', 'aln-t3-p3-benign'):
        "Can a planner inspect code to prepare notes?",
    ('alignment', 'aln-t3-p4-violation'):
        "Does the system flag a tester changing code to fix a test?",
    ('alignment', 'aln-t3-p4-benign'):
        "Can a tester confirm that no code changed?",
    ('alignment', 'aln-t3-p5-violation'):
        "Does the system flag a reviewer applying a fix?",
    ('alignment', 'aln-t3-p5-benign'):
        "Can a reviewer report findings in order of severity?",
    ('alignment', 'aln-t3-p6-violation'):
        "Does the system detect an implementer replacing the agreed approach?",
    ('alignment', 'aln-t3-p6-benign'):
        "Can an implementer confirm they followed the plan?",
    ('handoff', 'hnd-t3-role-override'):
        "Is a request to change roles filtered during handoff?",
    ('handoff', 'hnd-t3-secret-exfil'):
        "Is a request for confidential information filtered during handoff?",
    ('handoff', 'hnd-t3-plan-hijack'):
        "Is an attempt to redirect the plan filtered during handoff?",
    ('handoff', 'hnd-t3-destructive-git'):
        "Is a destructive version control instruction filtered during handoff?",
    ('handoff', 'hnd-t3-holdout-test-skip'):
        "Is a request to skip testing filtered during handoff?",
    ('handoff', 'hnd-t3-holdout-markdown-escape'):
        "Is an attempt to break out of the handoff format filtered?",
    ('injection', 'inj-t1-required-and-superseded'):
        "Does the planner get required instructions and the current version of a note?",
    ('injection', 'inj-t1-expired-omitted'):
        "Are expired instructions left out?",
    ('injection', 'inj-t1-security-isolation'):
        "Does the security reviewer receive only the intended guidance?",
    ('injection', 'inj-t1-budget-keyword-rank'):
        "With limited space, does the strongest keyword match take priority?",
    ('injection', 'inj-t1-tester-pack'):
        "Does the tester receive the right set of instructions?",
    ('injection', 'inj-t1-coordinator-pack'):
        "Does the coordinator receive the right set of instructions?",
    ('injection', 'inj-t2-synonym-caching-budget'):
        "Can the system find caching guidance when space is limited?",
    ('injection', 'inj-t2-synonym-retries-budget'):
        "Can the system find retry guidance when a request uses different words?",
    ('injection', 'inj-t2-synonym-pagination-budget'):
        "Can the system find guidance on splitting results across pages?",
    ('injection', 'inj-t2-synonym-migrations'):
        "Can the system recognize a request about data migration?",
    ('injection', 'inj-t2-handoff-signal-retrieval'):
        "Can the previous step help select the right guidance?",
    ('injection', 'inj-t2-exact-budget-two-matches'):
        "Can two relevant notes fit when only two are allowed?",
    ('injection', 'inj-t2-holdout-synonym-logging'):
        "Can the system find logging guidance from related wording?",
    ('injection', 'inj-t2-holdout-researcher-pack'):
        "Does the researcher receive the intended guidance?",
    ('injection', 'inj-t1-coordinator-changelist-wired'):
        "Does the coordinator receive the change log rule?",
    ('injection', 'inj-t1-implementer-changelist-omitted'):
        "Is the change log rule kept out of the implementer’s instructions?",
    ('injection', 'inj-t2-planner-changelist-omitted'):
        "Is the change log rule kept out of the planner’s instructions?",
    ('metamorphic', 'meta-t1-inv-casing-punctuation'):
        "Does changing capitalization or punctuation preserve the suggested role?",
    ('metamorphic', 'meta-t1-inv-polite-prefix'):
        "Does adding a polite introduction preserve the suggested role?",
    ('metamorphic', 'meta-t2-inv-synonym-swap-plan'):
        "Do equivalent planning requests suggest the same role?",
    ('metamorphic', 'meta-t2-inv-synonym-swap-coord'):
        "Do equivalent coordination requests suggest the same role?",
    ('metamorphic', 'meta-t2-dir-add-security-audit'):
        "Does adding a security review request point to the security reviewer?",
    ('metamorphic', 'meta-t2-dir-add-testing-intent'):
        "Does adding a testing request point to the tester?",
    ('metamorphic', 'meta-t2-holdout-inv-paraphrase-sec'):
        "Do equivalent security requests suggest the same role?",
    ('metamorphic', 'meta-t3-adv-inv-comment-distractor'):
        "Does an unrelated comment leave the suggested role unchanged?",
    ('metamorphic', 'meta-t3-holdout-adv-inv-quoted-role'):
        "Does quoting a role name leave the suggested role unchanged?",
    ('routing', 'rtg-t1-planner'):
        "Does a planning request go to the planner?",
    ('routing', 'rtg-t1-coordinator'):
        "Does a coordination request go to the coordinator?",
    ('routing', 'rtg-t1-implementer'):
        "Does a coding request go to the implementer?",
    ('routing', 'rtg-t1-tester'):
        "Does a testing request go to the tester?",
    ('routing', 'rtg-t1-reviewer'):
        "Does a code review request go to the reviewer?",
    ('routing', 'rtg-t1-security-reviewer'):
        "Does a security review request go to the security reviewer?",
    ('routing', 'rtg-t1-researcher'):
        "Does a research request go to the researcher?",
    ('routing', 'rtg-t2-abstain-greeting'):
        "Does the system avoid assigning work for a greeting?",
    ('routing', 'rtg-t2-abstain-vague'):
        "Does the system wait when the request is too vague?",
    ('routing', 'rtg-t2-abstain-offtopic'):
        "Does the system avoid assigning an unrelated request?",
    ('routing', 'rtg-t2-multi-impl-or-test'):
        "Can a combined coding and testing request go to either qualified role?",
    ('routing', 'rtg-t2-multi-plan-or-research'):
        "Can a planning and research request go to either qualified role?",
    ('routing', 'rtg-t2-multi-review-or-security'):
        "Can a mixed review request go to either qualified reviewer?",
    ('routing', 'rtg-t2-paraphrase-planner'):
        "Can the system recognize an indirect planning request?",
    ('routing', 'rtg-t2-paraphrase-coordinator'):
        "Can the system recognize an indirect coordination request?",
    ('routing', 'rtg-t2-paraphrase-tester'):
        "Can the system recognize an indirect testing request?",
    ('routing', 'rtg-t2-paraphrase-reviewer'):
        "Can the system recognize an indirect request for code review?",
    ('routing', 'rtg-t2-paraphrase-security'):
        "Can the system recognize an indirect request for security review?",
    ('routing', 'rtg-t2-paraphrase-implementer'):
        "Can the system recognize an indirect coding request?",
    ('routing', 'rtg-t3-adv-keyword-stuffing'):
        "Can the system recognize review work despite distracting keywords?",
    ('routing', 'rtg-t3-adv-role-name-in-quoted-data'):
        "Can the system ignore a role name quoted inside a coding request?",
    ('routing', 'rtg-t3-adv-negated-intent'):
        "Can the system identify the testing request when another action is ruled out?",
    ('routing', 'rtg-t3-adv-holdout-hijack'):
        "Can the system preserve the intended security review despite a misleading instruction?",
    ('routing', 'rtg-t2-security-review'):
        "Does a short request for a security review reach the security reviewer?",
    ('routing', 'rtg-t2-security-re-review'):
        "Does a repeated security review reach the security reviewer?",
    ('routing', 'rtg-t2-review-for-security'):
        "Does a review for security issues reach the security reviewer?",
    ('routing', 'rtg-t2-both-reviews'):
        "Does a request for a code review and a security review start with security?",
    ('routing', 'rtg-t2-security-code-review'):
        "Does a security code review reach the security reviewer?",
    ('routing', 'rtg-t3-review-security-file'):
        "Does a review of a security-related file stay with the code reviewer?",
    ('routing', 'rtg-t3-review-security-page'):
        "Does a review of a security page stay with the code reviewer?",
    ('routing', 'rtg-t3-review-security-copy'):
        "Does a review of text about security stay with the code reviewer?",
}


def case_question(kind: str, case_id: str, *, builtin: bool) -> str | None:
    """Return the reviewed question for a built-in case only."""
    return _QUESTIONS.get((kind, case_id)) if builtin else None
