# Game Dev Studio pilot

**First specialized organization, now available for a supervised CLI pilot.** Keep RealityRode Engineering (`default`) as the permanent control. The isolated `game-dev-studio` template binds an organization to its target checkout and provides a seven-stage delivery workflow. The pilot asks whether specialization saves the director time or improves the result at a comparable cost. Unity evidence and paired trials remain open.

Start with one original scene and one mechanic. A studio provides fast feedback on coordination, asset handling and creative decisions. Internal success does not establish market demand. Test with an independent team before packaging the organization for sale.

## One room, one character, one dash

> I want to dodge through a narrow opening without going through walls. Show me when I can dash again, even in a busy fight. Keep the movement responsive and the character easy to follow.

Freeze the scene, engine and package versions, approved assets, target device, input sequence and source commit. Agree on distance, duration, collision tolerance and performance budget before either team starts. For this trial use a one-second cooldown in game time. Pausing must freeze that clock. The readiness cue must match the first legal frame of the next dash.

### First team

The human director owns intent and final acceptance. Start with five working roles and retain independent code and security reviews. Keep the watchdog outside the approval chain.

| Role | Owns | Handoff and limits |
| --- | --- | --- |
| Producer | Ticket breakdown, dependencies, budget and integration order | Send each worker the work type, assigned paths, input references and checks. Cannot approve releases or expand grants. |
| Game designer | Player brief, timing and visual priorities | Agree on constraints with the director. Define examples before implementation. No unilateral changes to the acceptance criteria. |
| Gameplay engineer | Movement, collision, pause and cooldown behavior | Publish one authoritative readiness state. Supply an input replay and measured trajectory. Do not edit protected tests. |
| UI and effects artist | Cooldown indicator, trail and presentation assets | Read gameplay state instead of starting a second timer. Capture quiet and busy scenes. Use assets with recorded permission and origin. |
| QA tester | Reproduction, independent replay and build evidence | Check repeated input, narrow gaps, walls, pause, restart and a second frame rate. Report the failing build and route defects without repairing the candidate. |

Separate scene ownership before parallel work. Each contributor owns distinct scripts, prefabs, assets and associated metadata. Assign one integrator to any shared scene. If two changes need the same file, serialize them. Add animation, 3D, audio, engine or balance specialists only when repeated evidence shows a bottleneck.

### Delivery sequence

1. The director approves the brief. The producer separates behavior, feedback and verification tickets. The designer records measurable constraints and open creative questions.
2. Gameplay and UI agree on the readiness signal. The engineer and artist work in isolated paths. The producer integrates only compatible revisions, with a recorded owner for shared files.
3. Build from a clean checkout. QA replays the frozen inputs against that candidate. Compare the indicator with the actual movement state. Inspect logs, frame timing and before-and-after clips.
4. Return timing defects to gameplay, visibility defects to UI and ambiguous intent to design. Combined defects go to the producer for dependency ordering. Rebuild and rerun affected and integrated checks. Bound retries by budget and escalate unresolved issues.
5. Retain independent code and security review. The director plays the candidate and accepts, rejects or requests changes. Attach the decision to the exact build. No store upload, merge or public release follows automatically.

The studio CLI now constrains handoffs to the seven workflow roles and routes QA/reviewer rework to the producer. Keep defect triage supervised and manual; the checks do not select per-defect destinations or authorize publication. See [operator instructions](#operator-instructions).

## Implementation sequence and acceptance

| Step | Proposed change surface | Evidence of completion |
| --- | --- | --- |
| 1. Isolated organization | [Organization creation](../../packages/pipeline/src/pipeline/orgs.py#L99-L146), `orgs/game-dev-studio/org.yaml`, organization knowledge and evals | Create from the game-dev-studio template in an isolated workspace with a required target repo. Validate the seven-step workflow and confirm default organization behavior is unchanged. |
| 2. Specialist routing | Organization role cards, workflow, benchmark role discovery and handoffs | Supervised CLI workflow and routing coverage exist. Wrong target repositories and unauthorized role or assignment changes are rejected. The routing report covers all seven active roles. |
| 3. Unity adapter | Engine-specific implementation behind a common interface in `packages/runtime/`, with tests in the game project | Produce a playable build and fresh test results from the pinned revision. A failed compile, missing artifact or stale report blocks verification. A mock adapter can exercise the same workflow without Unity. |
| 4. Director review | Protected capture store, comparison view and reviewed proposals | Compare matched clips and live builds without team labels. Record a decision, withdraw it and verify that another project cannot retrieve the examples. |
| 5. Pilot decision | [Paired studio benchmark](studio-benchmarks.md) | Share a sanitized scorecard of failures and costs only with owner-approved recipients. Require separate permission for external distribution. Keep the simpler organization if extra handoffs do not earn their cost. |

The [multi-organization design](multi-organization-architecture.md) shows a broader example roster. The current [creation test](../../packages/pipeline/tests/test_orgs_cli.py#L29-L42) checks a copy of the software template. The isolated CLI handoff has exercised all seven stages; this does not demonstrate Unity execution.

## Unity first, common evidence format

The adapter accepts a project and revision, environment manifest, scenario, replay inputs, permitted outputs and resource budget. It exposes narrow operations to prepare the scene, build, run checks, capture and read results. It returns the build identity, platform, test report, timings, captures, diagnostics and explicit failure reason. The [organization runtime](organization-runtime.md) checks each request and independently verifies outputs. Keep editor APIs, file conventions and licenses inside the adapter.

Use [Unity Test Framework](https://docs.unity3d.com/6000.0/Documentation/Manual/com.unity.test-framework.html) for suitable logic and play-mode checks. Capture performance on comparable hardware using the [performance testing API](https://docs.unity3d.com/6000.0/Documentation/Manual/com.unity.test-framework.performance.html) where available. Check rendered effects in a graphics-capable run. Record a missing graphics environment as unavailable. A screenshot cannot establish responsiveness.

Each candidate needs a build reference, revision, environment, input trace, test report, performance sample, matched clips, review history and director decision. Keep binaries and unreleased material in restricted artifact storage. Pass references through handoffs. Never give the build worker store credentials.

## Creative decision memory

When two versions meet the hard requirements, ask the director to play both in randomized order. Offer A, B, tie and neither. Record which build they would keep and why, separately from player observations. For example, a shorter trail may keep an incoming attack visible. That choice can guide the next effect without forbidding a longer trail elsewhere.

Store the original brief, alternatives, approved and rejected revisions, reason, owner, date, visibility, project and applicability. Respect rights and retention for every capture. Retrieve only authorized examples and show their origin. Let the owner correct, supersede or withdraw a preference. Promotion to a mandatory rule needs an explicit proposal, replay and approval. Do not export private examples with a template.

A successful Unity pilot must end with a build the director can play, a traceable decision and a reproducible test for the next change. The CLI workflow alone does not meet that bar. The next portability check uses another team's original scene, followed by a non-code workflow.

## Operator instructions

Create a separate organization from the installed template and point it at an operator-trusted local Git checkout. The trust boundary includes checkout contents, Git attributes and Git configuration. Require at least one commit before work starts. This is a local trust model with no OS sandbox and no independent actor identity. The operator remains responsible for the checkout and its configuration. Run from the RealityRode checkout with the project interpreter and package source paths configured:

```powershell
python -B -m pipeline.orgs create studio-sandbox --name "Studio sandbox" --template game-dev-studio --target-repo D:\games\sample-game
python -B -m pipeline.orgs validate studio-sandbox
```

Start a supervised workflow admission in the target checkout. Use one session ID for the supervised ticket and one workflow-run ID; the session advances through each role. The producer records an approved brief, acceptance checks, dependencies, budget and non-overlapping assigned paths. At every stage, record an explicit passing in-scope turn before handoff. Handoff checks require unchanged HEAD and report observed dirty files. Keep the grant empty and read-only. Include `game data/` and `traces/` in assigned paths when needed:

```powershell
$session = 'dash-pilot-01'
$workflowRun = 'dash-pilot-run-01'
python -B -m pipeline.session_hook admit --session $session --task "<approved ticket>" --workflow game-delivery --workflow-run-id $workflowRun --assigned-paths "Docs/brief.md" --repo D:\games\sample-game --org studio-sandbox
python -B -m pipeline.session_hook record --session $session --actions "read_file" --outcome passed --shell-ran --assigned-paths "Docs/brief.md" --repo D:\games\sample-game --org studio-sandbox
python -B -m pipeline.session_hook handoff --session $session --text "<decisions, evidence, open questions and next checks>" --assigned-paths "Docs/design.md" --repo D:\games\sample-game --org studio-sandbox
```

Each workflow session advances through producer, game designer, gameplay engineer, UI/effects artist, QA tester, reviewer and security reviewer. Keep each turn to the active role’s ticket. When the routing suggestion meets its confidence threshold, `--auto-role` creates a standalone single-role ticket. Otherwise it starts a producer workflow. Use explicit `--workflow game-delivery` admission for the supervised seven-stage handoff. Re-admission does not change an active studio role. Role and path changes require handoff or rework. A failed verification needs a passing rerun before handoff.

QA and either reviewer may return a defect to the producer for bounded rework:

```powershell
python -B -m pipeline.session_hook rework --session $session --reason "<defect and evidence>" --target-role role-producer --assigned-paths "Docs/design.md" --repo D:\games\sample-game --org studio-sandbox
```

The director decides whether to retry or stop after defects. After rework, rebuild and rerun affected and integrated checks against the new revision. Set the record outcome and shell flag to match checks actually run. Completion after security review records the director-decision boundary. The director reviews the exact candidate and evidence, resolves creative ambiguity and decides acceptance. Agents cannot merge, upload to a store, publish externally or release a build.

To reproduce the dashboard view, set `PYTHONPATH` to every `packages/*/src` directory and export outside the checkout:

```powershell
python -B -m pipeline.export_ui --org studio-sandbox --out D:\reality-rode\output\dashboard-main\studio-sandbox
```

Reproduce checks with `python -B -m pytest -q packages/pipeline/tests/test_game_studio_org.py packages/pipeline/tests/test_orgs_cli.py`, `python -B -m pytest -q packages/pipeline/tests/test_studio_handoff.py` and `python -B -m pipeline.ci_gate`. The latest pilot blocked all seven premature handoffs, advanced on seven recorded passes, covered 23 routing cases and reported 117/117 evals. No Unity build or 36-attempt paired pilot is claimed. Priority 5 still requires a Unity adapter, playable candidate, revision-bound input trace and checks. Priority 6 still requires six paired tickets with blind creative acceptance, player observations, cost and review-time reporting.
