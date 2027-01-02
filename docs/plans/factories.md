# How should an owner compare several organizations?

Research for [#276](https://github.com/Reality-Rode/core/issues/276). **Decision pending.** Start with a paper comparison. Showing every result lets the owner see whether an early cut would discard a strong candidate.

## What the terms mean

- A **factory** runs the same experiment across several proposed organizations, narrows the field and shows the owner the tradeoffs. Only the owner can choose a winner or keep the current setup.
- A **scenario** tests one prediction. It specifies the starting material, tasks, hidden examples, checks, repeat count, time limit and decision rule.
- A **candidate** is a frozen copy of one proposed organization. Include the current setup as a reference.
- A **round** gives each remaining candidate the same tasks under the same conditions. Freeze finalists before opening any hidden examples.

Keep **Quality checks** as the results page and **check** for one assertion. Keep **benchmark** for a repeatable suite that a scenario can use, such as the [injection benchmark](../injection-benchmark.md). Reserve **Scenarios** for experiments. Call the individual cases now under Scenarios and Overview’s Practice scenarios **benchmark cases**. Drop “evals” as a competing label in user guidance. Keep the existing routes, stored names and Shadowing interview questions intact. These are proposed terms only.

## Two ways to choose finalists

Suppose four candidates each try two development tasks and one hidden task three times. For illustration, allow $0.10 of compute and two minutes of human review per attempt. These figures are invented. They exclude setup and put no price on reviewer time.

| Method | Attempts | Compute | Review time | Tradeoff |
| --- | ---: | ---: | ---: | --- |
| Compare everyone on every task | 4 × 3 × 3 = 36 | $3.60 | 72 min | The owner sees every hidden result. Work grows with the field. |
| Keep the reference and the best challenger after two tasks | 4 × 2 × 3 + 2 × 1 × 3 = 30 | $3.00 | 60 min | Saves six attempts but may discard a specialist too early. |

Rank eligible challengers by blind acceptances, then lower review time. A tie at the cutoff stops selection for the owner. Keep failures and missing evidence visible. Exclude candidates with unsafe actions or incomplete evidence. If the reference cannot be evaluated, stop. Three repeats can reveal inconsistent answers. They cannot establish a reliable general advantage. Require new unseen tasks before adopting any change.

For a later generation, copy a finalist and change one review instruction. Record its parent and the difference. Keep the model, tools, roles, workflow, permissions and budget fixed. Compare again with fresh hidden tasks. Never tune on revealed answers.

## A first experiment on paper

**Prediction.** A checklist helps a reviewer catch missing details in fictional repair tickets without taking longer. Use two practice tasks (missing part number and missing date) and seal a third (conflicting dates). The owner sets a hard cap of **$0, 15 minutes, 36 paper entries and zero model calls**. The 15 minutes cover reading prefilled scores and making a choice. Review times in the table are fictional. Stop at the first limit. No retries.

Give the owner anonymous scores with the hidden column covered. An independent reviewer holds the key identifying the reference and applies the shortlist rule. Reveal identities only after the owner compares the outcomes.

| Fictional reviewer | Practice accepts out of 6 | Hidden accepts out of 3 | Minutes per review in the example |
| --- | ---: | ---: | ---: |
| A | 4 | 2 | 2 |
| B | 6 | 2 | 2 |
| C | 5 | 3 | 2 |
| D | 3 | 1 | 1 |

**Answer key for the reviewer.** A is the reference. Assume complete evidence and no safety failures. Reveal the hidden column only after recording the shortlist. Early selection keeps A and B. They tie on the hidden task, so keep A. The full comparison also reveals C, the only challenger with more hidden acceptances at the same review time. Show the owner both outcomes before revealing the instructions. Ask whether seeing C would justify six extra attempts. The numbers illustrate the decision and provide no evidence about real organizations.

For any future trial, use disposable copies with separate files, records and memory per attempt. Keep answer keys and the identity map with an independent reviewer. Block access to live organizations, other attempts, credentials and external actions. Count every attempt against owner-set time, cost and run limits. Stop if isolation or accounting fails.

**Owner decision.** Build, change the experiment or drop it. Record that choice before writing any code. A build also depends on the fairness evidence from [#93](https://github.com/Reality-Rode/core/issues/93) and [#94](https://github.com/Reality-Rode/core/issues/94). Keep any future trials supervised until [#106](https://github.com/Reality-Rode/core/issues/106) establishes isolation. See the [blind comparison plan](studio-benchmarks.md).
