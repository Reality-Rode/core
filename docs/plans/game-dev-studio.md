# Game Dev Studio pilot

**Proposed first specialized organization.** Keep RealityRode Engineering (`default`) as the permanent control. Create `game-dev-studio` as an isolated second organization. Both teams should be able to turn the same brief into a build that the owner can play and verify. The pilot asks whether specialization saves the director time or improves the result at a comparable cost.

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

The existing [workflow loader](../../packages/pipeline/src/pipeline/session_hook.py#L96-L114) resolves a default rework target. Start with explicit producer triage and manual reassignment where supported. Add checked per-defect destinations before automating specialist recovery. Never let a missing generic implementer send work silently to the wrong role.

## Implementation sequence and acceptance

| Step | Proposed change surface | Evidence of completion |
| --- | --- | --- |
| 1. Isolated organization | [Organization creation](../../packages/pipeline/src/pipeline/orgs.py#L99-L146), `orgs/game-dev-studio/org.yaml`, organization knowledge and evals | Create from the base template in a disposable workspace. Set the game workflow, active roles, target repo and excluded starter IDs. Check that default roles, policies and tests still run unchanged. |
| 2. Specialist routing | Organization role cards, workflow, benchmark role discovery and handoffs | Route unfamiliar tickets and explicit work types. An excluded role cannot be selected. Wrong-project paths and unauthorized role changes fail. All active specialists appear in the routing report. |
| 3. Unity adapter | Engine-specific implementation behind a common interface in `packages/runtime/`, with tests in the game project | Produce a playable build and fresh test results from the pinned revision. A failed compile, missing artifact or stale report blocks verification. A mock adapter can exercise the same workflow without Unity. |
| 4. Director review | Protected capture store, comparison view and reviewed proposals | Compare matched clips and live builds without team labels. Record a decision, withdraw it and verify that another project cannot retrieve the examples. |
| 5. Pilot decision | [Paired studio benchmark](studio-benchmarks.md) | Share a sanitized scorecard of failures and costs only with owner-approved recipients. Require separate permission for external distribution. Keep the simpler organization if extra handoffs do not earn their cost. |

The [multi-organization design](multi-organization-architecture.md) shows a broader example roster. The current [creation test](../../packages/pipeline/tests/test_orgs_cli.py#L29-L42) checks a copy of the software template. A folder named after the studio does not demonstrate specialist execution.

## Unity first, common evidence format

The adapter accepts a project and revision, environment manifest, scenario, replay inputs, permitted outputs and resource budget. It exposes narrow operations to prepare the scene, build, run checks, capture and read results. It returns the build identity, platform, test report, timings, captures, diagnostics and explicit failure reason. The [organization runtime](organization-runtime.md) checks each request and independently verifies outputs. Keep editor APIs, file conventions and licenses inside the adapter.

Use [Unity Test Framework](https://docs.unity3d.com/6000.0/Documentation/Manual/com.unity.test-framework.html) for suitable logic and play-mode checks. Capture performance on comparable hardware using the [performance testing API](https://docs.unity3d.com/6000.0/Documentation/Manual/com.unity.test-framework.performance.html) where available. Check rendered effects in a graphics-capable run. Record a missing graphics environment as unavailable. A screenshot cannot establish responsiveness.

Each candidate needs a build reference, revision, environment, input trace, test report, performance sample, matched clips, review history and director decision. Keep binaries and unreleased material in restricted artifact storage. Pass references through handoffs. Never give the build worker store credentials.

## Creative decision memory

When two versions meet the hard requirements, ask the director to play both in randomized order. Offer A, B, tie and neither. Record which build they would keep and why, separately from player observations. For example, a shorter trail may keep an incoming attack visible. That choice can guide the next effect without forbidding a longer trail elsewhere.

Store the original brief, alternatives, approved and rejected revisions, reason, owner, date, visibility, project and applicability. Respect rights and retention for every capture. Retrieve only authorized examples and show their origin. Let the owner correct, supersede or withdraw a preference. Promotion to a mandatory rule needs an explicit proposal, replay and approval. Do not export private examples with a template.

A successful first run ends with a build the director can play, a traceable decision and a reproducible test for the next change. The next portability check uses another team's original scene, followed by a non-code workflow.
