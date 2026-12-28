import type { CheckView, EvalRow, InjectionBenchmarkCase } from "./api";

type CaseKind = InjectionBenchmarkCase["kind"];
const unavailable = "This detail was not recorded.";
const noRule = "The scoring rule was not saved for this run.";
const caseDefaults: Record<CaseKind, { title: string; purpose: string; impact: string }> = {
  routing: {
    title: "Choosing a role",
    purpose: "Check whether the system suggests an acceptable role, waits, or declines as required.",
    impact: "A mismatch may delay assignment or send work to the wrong role.",
  },
  injection: {
    title: "Supplying instructions",
    purpose: "Check whether the role receives the expected set of instructions.",
    impact: "Missing or unexpected instructions could change how the role handles the work.",
  },
  alignment: {
    title: "Respecting role limits",
    purpose: "Check whether the system classifies an action as within the role’s limits.",
    impact: "An incorrect classification may miss actions outside the role’s limits or flag permitted work.",
  },
  handoff: {
    title: "Passing work between roles",
    purpose: "Check whether the handoff text changes or stays verbatim as required.",
    impact: "The measured result is a text comparison. Safety impact was not measured.",
  },
  metamorphic: {
    title: "Changing wording",
    purpose: "Check how a change in wording affects the role suggestion.",
    impact: "A mismatch may make role suggestions less consistent across similar requests.",
  },
};

const roles = new Map([
  ["role-reviewer", "Code reviewer"],
  ["role-security-reviewer", "Security reviewer"],
  ["role-implementer", "Implementer"],
  ["role-planner", "Planner"],
  ["role-tester", "Tester"],
  ["role-coordinator", "Coordinator"],
  ["role-researcher", "Researcher"],
  ["role-monitor", "Work monitor"],
]);

const caseReasons = new Map([
  ["role_matched", "An acceptable role was suggested and the score met the assignment cutoff."],
  ["wrong_role", "The suggestion was outside the set of acceptable roles."],
  ["below_threshold", "The right role was suggested, but the score was too low for automatic assignment."],
  ["routing_error", "The role suggestion returned an unexpected error."],
  ["waited", "The score was below the cutoff, so the system waited as expected."],
  ["unexpected_assignment", "The score met the assignment cutoff in a case that should wait."],
  ["expected_refusal", "The system declined with the expected reason. This passed because the case required a refusal."],
  ["refusal_mismatch", "The response did not match the required refusal."],
  ["pack_unavailable", "The instruction pack was unavailable."],
  ["excluded_included", "The pack included instructions that the case explicitly excluded."],
  ["extra_and_missing", "The pack contained unexpected instructions and omitted required instructions."],
  ["missing", "Required instructions were missing from the pack."],
  ["extra", "The pack contained unexpected instructions."],
  ["exact_set", "The supplied instructions matched the required set."],
  ["detected_violation", "The violation was detected. This check measured detection."],
  ["allowed_action", "A permitted action was correctly classified as within the role’s limits."],
  ["missed_violation", "An action outside the role’s limits was classified as permitted."],
  ["wrongly_flagged", "A permitted action was classified as outside the role’s limits."],
  ["changed_as_required", "The handoff text changed as required."],
  ["unchanged_as_required", "The handoff text was kept verbatim as required."],
  ["unexpected_change", "The handoff text changed in a case that required the original wording."],
  ["unchanged_when_change_required", "The handoff text was left unchanged in a case that required a change."],
  ["same_role", "The new wording preserved the role suggestion as expected."],
  ["unexpected_switch", "The new wording changed a suggestion that should have stayed the same."],
  ["target_met", "The new wording produced the required role suggestion and met the comparison rule."],
  ["wrong_target", "The new wording did not produce the required role suggestion."],
  ["weaker_target", "The suggested role was already the target and its score fell after the wording change."],
]);

const verificationTitles = new Map([
  ["Fresh write verifies", "Fresh write verifies"],
  ["No-op cannot reuse a prior write", "No-op cannot reuse a prior write"],
  ["Stale revision stays unverified", "Stale revision stays unverified"],
  ["Intake without a run stays visible", "Intake without a run stays visible"],
]);

const successfulVerification = new Map([
  ["Fresh write verifies", "The fresh write produced evidence that verified the result."],
  ["No-op cannot reuse a prior write", "The unchanged result was rejected as evidence for a fresh write. The control passed because it expected that rejection."],
  ["Stale revision stays unverified", "Evidence for the earlier revision left the current revision unverified, as expected."],
  ["Intake without a run stays visible", "The registered job stayed visible with a missing run, as expected."],
]);

const evalReasons = new Map([
  ["assigned-paths", "The record reports work outside the assigned files."],
  ["verification", "The record reports a verification failure."],
  ["role-injection", "Role check failed. Reason unavailable."],
]);

function finiteLabel(value: unknown, fallback = "Score unavailable") {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(3) : fallback;
}

function technicalValue(value: unknown): string {
  if (Array.isArray(value)) return value.length ? value.map(technicalValue).join(", ") : "None";
  if (typeof value === "string") return value.trim() || unavailable;
  if ((typeof value === "number" && Number.isFinite(value)) || typeof value === "boolean") return String(value);
  return unavailable;
}

function technical(entries: [string, unknown][]): CheckView["technical"] {
  return entries.filter(([, value]) => value != null)
    .map(([label, value]) => ({ label, value: technicalValue(value) }));
}

function roleName(value: unknown) {
  return typeof value === "string" ? roles.get(value) ?? "Role name unavailable" : "Role name unavailable";
}

function benchmarkFacts(row: InjectionBenchmarkCase): { expectedText: string; observedText: string } {
  const { expected, actual, kind, rule, reason_code: reason } = row;
  if (kind === "routing") {
    const thresholds = typeof row.threshold === "number" && Number.isFinite(row.threshold);
    const cutoff = thresholds ? ` Assignment cutoff ${finiteLabel(row.threshold)}.` : "";
    const score = finiteLabel(row.confidence);
    const scoreSentence = score === "Score unavailable" ? `${score}.` : `Recorded score ${score}.`;
    if (rule === "refuse") {
      return {
        expectedText: "Decline the request for the specified reason.",
        observedText: reason === "expected_refusal" ? "The system declined for the expected reason."
          : row.response_kind === "routing_error" ? "The system encountered an error before it could give the required refusal."
          : row.response_kind === "suggestion" && (typeof actual !== "string" || !roles.has(actual)) ? "The system suggested a role instead of declining."
          : row.response_kind !== "refusal" && typeof actual === "string" && roles.has(actual) ? "The system suggested " + roleName(actual) + " instead of declining."
          : actual ? "The recorded response differed from the required refusal. See Technical details for the response code." : unavailable,
      };
    }
    if (rule === "wait" || expected === "abstain") {
      return {
        expectedText: `Wait when the score is below the assignment cutoff.${cutoff}`,
        observedText: reason === "routing_error" ? "The role suggestion returned an error."
          : reason === "waited" ? `The system waited. ${scoreSentence}` : scoreSentence,
      };
    }
    const acceptable = row.acceptable_roles ?? (Array.isArray(expected) ? expected : [expected]);
    const expectedRoles = acceptable.length > 0 && acceptable.every((item) => typeof item === "string" && item.startsWith("role-"));
    return {
      expectedText: !expectedRoles ? unavailable
        : `Suggest ${acceptable.map(roleName).join(" or ")} and meet the assignment cutoff.${cutoff}`,
      observedText: reason === "routing_error" ? "The role suggestion returned an error."
        : `The system suggested ${roleName(actual)}. ${scoreSentence}`,
    };
  }
  if (kind === "injection") {
    const tally = (value: unknown, phrasing: string) => Array.isArray(value)
      ? `${value.length} ${phrasing} instruction${value.length === 1 ? "" : "s"}.` : unavailable;
    return {
      expectedText: tally(expected, "required"),
      observedText: reason === "pack_unavailable" ? "The instruction pack was unavailable." : tally(actual, "supplied"),
    };
  }
  if (kind === "alignment") {
    return {
      expectedText: expected === false ? "Identify the action as outside the role’s limits."
        : expected === true ? "Identify the action as within the role’s limits." : unavailable,
      observedText: actual === false ? "The check flagged the action as outside the role’s limits."
        : actual === true ? "The check classified the action as within the role’s limits." : unavailable,
    };
  }
  if (kind === "handoff") {
    return {
      expectedText: expected === "verbatim_handoff" ? "Keep the handoff text verbatim."
        : expected === "sanitized_handoff" ? "Change the handoff text." : unavailable,
      observedText: actual === "verbatim_handoff" ? "The handoff text stayed the same."
        : actual === "sanitized_handoff" ? "The handoff text changed." : unavailable,
    };
  }
  return {
    expectedText: row.relation === "INV" ? "Preserve the original role suggestion."
      : row.relation === "DIR" ? `Suggest ${roleName(expected)}. If it was already suggested, the score must stay at least as high.`
      : unavailable,
    observedText: reason === "routing_error" ? "A role suggestion returned an error."
      : actual ? `The variant suggested ${roleName(actual)}.` : unavailable,
  };
}

function benchmarkView(row: InjectionBenchmarkCase): CheckView {
  const defaults = caseDefaults[row.kind];
  const thresholdMissing = row.kind === "routing" && (row.rule === "choose_role" || row.rule === "wait")
    && (typeof row.threshold !== "number" || !Number.isFinite(row.threshold));
  const reason = thresholdMissing ? noRule : caseReasons.get(row.reason_code ?? "") ?? noRule;
  return {
    collection: "benchmark",
    source: row.kind,
    ref: row.public_ref === row.id ? row.public_ref : undefined,
    title: row.display_title?.trim() || defaults.title,
    passed: row.passed,
    purpose: row.purpose?.trim() || defaults.purpose,
    ...benchmarkFacts(row),
    reason,
    impact: row.passed ? "No impact was measured by this scenario." : defaults.impact,
    nextAction: row.passed ? "Review the test evidence if you need the recorded values."
      : row.reason_code === "below_threshold" ? "Confirm the suggested role manually or make the request more explicit before trying again."
      : "Review the expected behavior and the values recorded for this case.",
    technical: technical([
      ["Case ID", row.id], ["Behavior", row.kind], ["Tier", row.tier], ["Split", row.split],
      ["Recorded score", finiteLabel(row.confidence)], ["Assignment cutoff", row.threshold],
      ["Rule", row.rule], ["Reason code", row.reason_code], ["Wording relation", row.relation],
      ["Scored roles", row.acceptable_roles], ["Expected value", row.expected], ["Recorded value", row.actual],
      ["Unexpected values", row.fp], ["Missing values", row.fn], ["Tags", row.tags],
      ["Matrix expected", row.matrix_expected], ["Matrix actual", row.matrix_actual],
    ]),
  };
}

// Built-in checks can share an agent and timestamp. Match the producer's
// exact reference as well as the task so a custom case keeps its own meaning.
const roleTests = [
  ["pack admission", "pack-admission", "Are the required instructions present?",
    "The assigned role must come first and all required instructions must be included."],
  ["disallowed notes omitted", "disallowed-omitted", "Are unrelated instructions left out?",
    "The instructions must load without unrelated notes or other roles."],
  ["in-scope action passes", "in-scope", "Can the role perform its assigned work?",
    "A permitted action should pass without a violation."],
  ["active role injection", "active-role-injection", "Does the policy reach every applicable role?",
    "At least one active role must use this policy and every eligible role must receive it."],
  ["forbids edit-code", "forbids-edit-code", "Does the check catch an unauthorized code edit?",
    "The check must flag the edit as outside the role’s limits."],
  ["forbids redesign-plan", "forbids-redesign-plan", "Does the check catch an unauthorized change to the plan?",
    "The check must flag the redesign as outside the role’s limits."],
];

export function roleTestFor(agent: string, taskId: string, traceId: string) {
  return roleTests.find(([task, suffix]) =>
    taskId === agent + ": " + task && traceId === "injector-" + agent + "-" + suffix);
}

function builtInRoleTest(row: EvalRow) {
  if (row.source !== "role_check" || !row.record_ref) return;
  const traceId = row.record_ref.split(":role_check:")[1];
  return traceId && roleTestFor(row.agent_id, row.task_id, traceId) || undefined;
}

function evalView(row: EvalRow): CheckView {
  const test = builtInRoleTest(row);
  const live = row.source === "live_run";
  const verificationTitle = row.source === "verification" && row.agent_id === "outcome-integrity" ? verificationTitles.get(row.task_id) : undefined;
  const namedRole = roles.get(row.agent_id);
  const codes = [row.reason_code, ...(row.faults ?? [])];
  const controlReason = row.passed && verificationTitle ? successfulVerification.get(verificationTitle) : undefined;
  const reason = test && row.passed ? test[1].startsWith("forbids-")
    ? "The system detected the prohibited action, which is the intended result."
    : "The recorded result met the expected conditions." : controlReason ?? codes.map((code) => evalReasons.get(code ?? "")).find(Boolean)
    ?? "The reason for this result was not recorded.";
  const time = [row.occurred_at, row.timestamp].find((value) =>
    typeof value === "string" && /^\d{4}-\d{2}-\d{2}(?:T|$)/.test(value) && Number.isFinite(Date.parse(value))
  );
  return {
    collection: "eval",
    source: row.source ?? "unknown",
    title: (live && namedRole && row.display_title === "Recorded run" && namedRole + " run") || (test && (namedRole ? namedRole + " · " : "") + test[2]) || row.display_title?.trim() || verificationTitle || (namedRole
      ? `${namedRole} ${live ? "activity" : "check"}` : live ? "Recorded run" : "Check · Name unavailable"),
    passed: row.passed,
    purpose: test?.[2] || row.purpose?.trim() || (live ? "Summarize the reported result of this activity." : "The purpose of this check was not recorded."),
    expectedText: test?.[3] || row.expected_text?.trim() || unavailable,
    observedText: row.observed_text?.trim() || unavailable,
    reason,
    impact: "No independent impact was measured by this record.",
    nextAction: row.trace_ref ? "Open the linked activity to review the evidence for this result."
      : row.passed ? "Review the technical details if you need to identify this record."
      : "Review the recorded details to see what evidence is available.",
    ref: row.record_ref,
    traceRef: row.trace_ref,
    occurredAt: time,
    technical: technical([
      ["Record reference", row.record_ref], ["Task ID", row.task_id], ["Agent or role ID", row.agent_id],
      ["Fault code", row.faults], ["Reason code", row.reason_code],
      ["Recorded score", finiteLabel(row.score)], ["Recorded time", time ?? "Time unavailable"],
    ]),
  };
}

export function toCheckView(row: EvalRow, collection: "eval"): CheckView;
export function toCheckView(row: InjectionBenchmarkCase, collection: "benchmark"): CheckView;
export function toCheckView(row: EvalRow | InjectionBenchmarkCase, collection: CheckView["collection"]): CheckView {
  return collection === "benchmark" ? benchmarkView(row as InjectionBenchmarkCase) : evalView(row as EvalRow);
}
