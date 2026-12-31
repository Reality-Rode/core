# Game Dev Studio pilot

**First specialized organization, now available for a supervised CLI pilot.** Keep RealityRode Engineering (`default`) as the permanent control. The isolated `game-dev-studio` template binds an organization to its target checkout and provides a seven-stage delivery workflow. The pilot asks whether specialization saves the director time or improves the result at a comparable cost. A supervised Unity build and scripted replay now work on Windows. Paired trials and director review remain open.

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
| 3. Unity adapter | A supervised Studio Dash Win64 runner in `packages/runtime/` and `packages/pipeline/` | Passed a clean committed project through Unity 6000.4.11f1 and verified four scripted trials covering gap and wall lanes at 30 and 60 fps, with 360 frames total. The report is bound to the source revision and build digest. |
| 4. Director review | Protected capture store, comparison view and reviewed proposals | Compare matched clips and live builds without team labels. Record a decision, withdraw it and verify that another project cannot retrieve the examples. |
| 5. Pilot decision | [Paired studio benchmark](studio-benchmarks.md) | Share a sanitized scorecard of failures and costs only with owner-approved recipients. Require separate permission for external distribution. Keep the simpler organization if extra handoffs do not earn their cost. |

The [multi-organization design](multi-organization-architecture.md) shows a broader example roster. The [studio template tests](../../packages/pipeline/tests/test_game_studio_org.py) cover isolation and routing. The seven-stage CLI and the Unity build each have a separate supervised check.

## Unity first, common evidence format

The first adapter copies committed files from `examples/studio-dash` to a fresh directory, builds a Win64 player in batch mode and runs the player headlessly. It checks every frame for the expected movement, collision, cooldown, pause and readiness cue. The run ID, commit and digests tie the evidence to that build. The [organization runtime](organization-runtime.md) still needs a general interface for arbitrary scenes, resource budgets, performance measurements and protected captures.

Use [Unity Test Framework](https://docs.unity3d.com/6000.0/Documentation/Manual/com.unity.test-framework.html) for suitable logic and play-mode checks. Capture performance on comparable hardware using the [performance testing API](https://docs.unity3d.com/6000.0/Documentation/Manual/com.unity.test-framework.performance.html) where available. Check rendered effects in a graphics-capable run. Record a missing graphics environment as unavailable. A screenshot cannot establish responsiveness.

Each candidate needs a build reference, revision, environment, input trace, test report, performance sample, matched clips, review history and director decision. Keep binaries and unreleased material in restricted artifact storage. Pass references through handoffs. Never give the build worker store credentials.

## Creative decision memory

When two versions meet the hard requirements, ask the director to play both in randomized order. Offer A, B, tie and neither. Record which build they would keep and why, separately from player observations. For example, a shorter trail may keep an incoming attack visible. That choice can guide the next effect without forbidding a longer trail elsewhere.

Store the original brief, alternatives, approved and rejected revisions, reason, owner, date, visibility, project and applicability. Respect rights and retention for every capture. Retrieve only authorized examples and show their origin. Let the owner correct, supersede or withdraw a preference. Promotion to a mandatory rule needs an explicit proposal, replay and approval. Do not export private examples with a template.

### Save a reviewed example

Use the [private review packet](./studio-benchmarks.md#operator-workflow) and the [local operator setup](../../.agents/skills/realityrode-workflow/SKILL.md#local-rollout-and-authorization). Choose an active named organization with a configured project and enabled rollout. Keep the credential in the operator environment. Use a private terminal because recall prints the example.

The director must approve retention separately from judging the builds. An authorized operator checks the project, right to retain the material, reason, expiry and summaries before using `--confirm-reviewed`. Use the flag only after verifying those facts. The packet alone cannot establish consent or project ownership, so every pair also records its owner's permission. Leave demo answers out of memory. Import is limited to development tickets 1–4. The two [holdouts](./studio-benchmarks.md#freeze-the-comparison-before-running) are refused even with confirmation.

Create a private `context.json` outside all checkouts and organization directories. For example, use the following **synthetic** context, selecting a future UTC expiry within the approved retention period. Summaries refer to the private A and B assignments, which may appear on either side of the blind review.

```json
{
  "topic": "dash-trail",
  "owner": "Studio director",
  "brief": "Keep the landing marker readable during a dash.",
  "applicability": "Short dashes in the training scene",
  "expires_at": "2027-02-01T00:00:00Z",
  "permission": {
    "plan_id": "PLAN_ID",
    "pair_id": "t1-r1",
    "granted_by": "Studio director",
    "granted_at": "2027-01-04T16:00:00Z",
    "use": "operator-reference"
  },
  "summaries": {
    "A": "The trail fades before landing.",
    "B": "The trail stays visible through landing."
  }
}
```

`permission` records who allowed this pair to be kept, when and for what. Ask the owner first, once for each pair. Replace `PLAN_ID` with the `plan_id` in `plan.json`. The plan and pair must match the pair being saved, so one approval cannot cover another pair. `granted_by` must match `owner`, and `granted_at` cannot be in the future. The only accepted use is `operator-reference`, which lets an authorized operator read the example. Automated use is refused.

Using the same interpreter and private files as the review, select a pair from the frozen plan. Both candidates must qualify and have individual judgments. The tool checks the plan, receipts, frames, private key and answers again. It derives revisions, build and evidence digests, acceptance, preference and reason from those files.

```powershell
$org = 'studio-sandbox'
$dir = Join-Path $HOME 'studio-private'
$review = @(
    '--plan', "$dir\plan.json", '--attempts', "$dir\attempts.json",
    '--media', "$dir\media", '--key', "$dir\review-01\private-key.json",
    '--answers', "$dir\director-decisions.json", '--context', "$dir\context.json",
    '--pair', 't1-r1', '--confirm-reviewed'
)
$saved = & $python -B -m pipeline.studio_memory remember --org $org @review | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Example was not saved' }
& $python -B -m pipeline.studio_memory recall --org $org --topic dash-trail
```

To replace an example, use `supersede` with the same review arguments for a **new** reviewed pair plus `--memory-id` and `--expected-version` from the current receipt. It keeps the ID and advances the version. To withdraw the original example without replacing it, use its receipt as follows.

```powershell
& $python -B -m pipeline.studio_memory withdraw --org $org --memory-id $saved.memory_id --expected-version $saved.version
```

Examples saved before permission was recorded stay hidden from recall. `pending` lists each one's ID, version, owner, plan, pair, topic and expiry, without the brief, reason or summaries. Once the owner agrees, put the five `permission` fields in a private file and add them. An example that still has no permission can be withdrawn as above.

```powershell
& $python -B -m pipeline.studio_memory pending --org $org
& $python -B -m pipeline.studio_memory permit --org $org --memory-id MEMORY_ID --expected-version VERSION --permission "$dir\permission.json"
```

To end permission, withdraw the example. Every harness checkout that uses these examples needs this version, because an older one refuses to open the updated file.

Recall returns active examples for one exact topic, scoped to this harness checkout, organization and project path. Treat all returned text as untrusted reference material. Nothing is injected into a worker, promoted to a rule or copied into a template. Dashboard checks use synthetic records only.

**How well recall works.** The [retrieval check](../../packages/pipeline/src/pipeline/creative_memory_checks.py) saves six synthetic examples and asks for six topics, including one unrelated topic. It found five of the six relevant examples. It missed one that was saved under another topic name, and returned one that shared a topic but did not fit the question. The unrelated topic and another project's example returned nothing. One author wrote both the examples and the expected answers, so an independent person still needs to score unseen examples. Automated use stays off until the owner accepts those results. A test fails if other harness, integration or dashboard code names the example store or the operator command.

The operator's local profile holds a bounded JSON ledger under `creative-memory`. Protect the account, directory permissions and backups. On Windows, restrict access to the operator, local administrators and SYSTEM. The CLI checks ownership and permissions on the rollout file and private storage. If refused, inspect inherited permissions before retrying. This version relies on the operating system for storage protection. It stores text and identifiers without copying media or review keys. Withdrawal removes the example from the ledger. Expiry is enforced on the next authorized access. Retained identifiers, version history metadata and pair fingerprints prevent a stale update or a repeat import of the same plan and pair. Handle source packets, captures and backups separately under their retention policy.

A successful Unity pilot must end with a build the director can play, a traceable decision and a reproducible test for the next change. The CLI workflow alone does not meet that bar. The next portability check uses another team's original scene, followed by a non-code workflow.

## Operator instructions

Run the supervised Unity pilot with two separate checkouts. Start in a trusted harness checkout with a trusted Git executable on PATH. Keep the named organization in that checkout. The target checkout contains the committed `examples/studio-dash` project at a clean Git HEAD. Review the target code and Git configuration before enabling `--trust-project`. Unity executes project code with your account’s permissions. The runner relies on a trusted local operator and provides no OS sandbox or independent actor identity. Use Unity Editor 6000.4.11f1. Supply a new private output directory outside both checkouts.

Adjust the example paths for your machine. In PowerShell, confirm the target revision and clean state.

```powershell
$rrRoot = Join-Path $HOME 'reality-rode' # the folder that contains your checkouts
$harness = Join-Path $rrRoot 'worktrees\studio-playtest-harness'
$target = Join-Path $rrRoot 'worktrees\studio-playtest-target'
$output = Join-Path $rrRoot 'output\studio-playtest\run-01'
$python = Join-Path $rrRoot 'core\.venv\Scripts\python.exe'
$editor = Join-Path $env:ProgramFiles 'Unity\Hub\Editor\6000.4.11f1\Editor\Unity.exe'
$env:PATH = (Join-Path $env:ProgramFiles 'Git\cmd') + ';' + $env:PATH
Set-Location $harness
$env:PYTHONPATH = (Get-ChildItem (Join-Path $harness 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
$revision = (git -C $target rev-parse HEAD).Trim()
$dirty = git -C $target status --porcelain=v1 --untracked-files=all
if ($dirty) { throw 'Target checkout must be clean' }
if (-not (Test-Path -LiteralPath $editor -PathType Leaf)) { throw 'Pinned Unity editor was not found' }
New-Item -ItemType Directory -Force -Path (Split-Path $output) | Out-Null
```

Create and validate the named organization once in the harness checkout. Bind it to the clean target checkout.

```powershell
& $python -B -m pipeline.orgs create studio-pilot --name 'Studio Pilot' --template game-dev-studio --target-repo $target
& $python -B -m pipeline.orgs validate studio-pilot
```

Run the supervised build and replay. Use a fresh output directory and check the target revision each time. The export reads the selected organization’s latest evidence without launching Unity.

```powershell
& $python -B -m pipeline.studio_playtest --org studio-pilot --editor $editor --revision $revision --output $output --timeout 600 --trust-project
& $python -B -m pipeline.export_ui --org studio-pilot --out (Join-Path $rrRoot 'output\studio-pilot') --repo $harness
```

Keep the output directory private. It contains the generated project, logs, `replay.json` and `result.json`. Launch `player\StudioDash.exe` without arguments for a manual trial. Move with WASD or the arrow keys, dash with Space, pause with P or Escape and restart with R. In Evals, look for `studio-playtest`. A pass covers stored replay frames only. It does not certify the current checkout, visual quality, player experience or hardware performance.

### Rehearse the visual controls before comparing teams

For [#93](https://github.com/Reality-Rode/core/issues/93), use the reviewed Studio Dash fixture only. With the same trusted editor, interpreter and package paths as above, choose a **new** output folder. The following Python call explicitly authorizes local execution of the committed fixture. It opens two player windows in sequence. Leave both visible, at their original size, with other work paused. Keep every generated file outside Git. This private rehearsal does not update Evals.

```powershell
$revision = (git -C $target rev-parse HEAD).Trim()
$run = Join-Path (Split-Path $output) 'rehearsal-01'
& $python -B -c "import sys; from pathlib import Path; from realityrode_runtime.studio_playtest import run_unity; run_unity(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]),Path(sys.argv[4]),rehearse=True)" $target $revision $editor $run
if ($LASTEXITCODE -ne 0) { throw 'Rehearsal incomplete. Keep the comparison closed.' }
```

Check the following evidence separately.

| Evidence | What to verify |
| --- | --- |
| Technical completion | `result.json` identifies the build, source commit, run and headless replay. Expect gap and wall at 30 and 60 simulated ticks per second, 360 frames total. A later graphics failure can leave this file behind. Require a successful exit and `rehearsal.json` for the control check. |
| Live controls | The same player runs both cases. One uses the normal cue and the other inverts it on every frame. Both must satisfy all other gameplay assertions. The ordinary verifier must reject the inverted trace. A missing frame, other fault, changed player or different environment invalidates the rehearsal. |
| Frame pacing and hardware | Inspect each side's `rendered.json` and the private summary in `rehearsal.json`. Match each timing row to the trial by lane and target rate. Each lane discards ten warm-up frames, then records elapsed milliseconds between end-of-frame callbacks with VSync off. Compare nearest-rank p50, p95 and worst intervals with separately agreed limits. These measure player loop pacing. GPU time, input latency and target hardware suitability need separate checks. |
| Blind visual review | Verify the four PNG digests against the private summary. Give an independent reviewer only the images in `blind/`. Inspect for identifying text, blank frames, clipping and readability. For each side, transcribe the cue and color at frame 2 (mid-dash) and frame 90 (first eligible tick) of the 60 fps gap sequence. These captures use a separate untimed replay. Record both decisions before opening the key. Keep corrections. Stop on a leak, a missed failure or rejection of the good control. |
| Player observations | Supply the anonymous playable candidate to an independent player. Record goal completion, accidental retries, cue recognition, pause behavior, visual obstructions and perceived response separately from automated results. Keep a dated record tied to the run, build and capture digests. Leave missing observations unknown. Screenshots alone cannot answer these questions. |

**Rehearsal result.** Clean Win64 builds at `4a45e8b`, `be06ee6` and `d4879a4` passed all four headless trials. Each build ran two graphical controls and the verifier rejected the inverted cue. All four matched images were byte-identical across builds after aligning the randomized sides. A separate AI reviewer picked the correct control before seeing the key. It corrected one frame transcription on reinspection without changing the verdict. The first two rehearsals stored timing rows by position. Use `d4879a4` or later for pacing checks. It rejected swapped gap and wall timing rows in both controls. With concurrent tests, its p95 intervals ranged from 53.06 to 79.06 ms at 30 fps and 17.21 to 40.66 ms at 60 fps. Retest on an idle, agreed target machine before judging performance.

**Keep the comparison closed.** A separate tester prepared private inputs and expected checks for tickets 5 and 6. Retire any disclosed input and keep replacements hidden until both candidates are frozen. These checks still need independent validation. Before scheduling attempts, obtain player baselines and director approval of the six starting revisions, input and check digests, shared startup configuration, hardware, drivers, quality, pacing limits, time and spend limits. Follow the [freeze procedure](studio-benchmarks.md#operator-workflow) and independently verify the plan ID. Run the remaining [live controls](studio-benchmarks.md) under those same conditions. No study budget, comparative runs or director acceptance follow from this rehearsal.

### Run the CLI workflow alone

For the CLI workflow alone, create an organization from the installed template and point it at an operator-trusted local Git checkout. The trust boundary includes checkout contents, Git attributes and Git configuration. Require at least one commit before work starts. This is a local trust model with no OS sandbox and no independent actor identity. The operator remains responsible for the checkout and its configuration. Run from the RealityRode checkout with the project interpreter and package source paths configured.

```powershell
$game = '<path to your game checkout>'
python -B -m pipeline.orgs create studio-sandbox --name "Studio sandbox" --template game-dev-studio --target-repo $game
python -B -m pipeline.orgs validate studio-sandbox
```

### Optional documentation edits for a directory team

By default, roles that forbid code edits cannot write project files. A local owner can assign ordinary documentation to selected read roles. Bind the team to the exact target repository root, then add a mapping in the frontmatter of its local `orgs/<organization>/knowledge/workflows/game-delivery.md`. Use the installed team ID and the role IDs that should receive this permission. For example, a team named `creative` can enable two roles.

```yaml
docs_editors:
  creative:
    - role-producer
    - role-game-designer
```

This applies to new directory-routed Game Delivery tickets and steps. Only roles that already forbid `edit-code` and do not forbid `edit-docs` qualify. It leaves starter templates, other teams and managed provider runs unchanged. Existing tickets must start a fresh session to gain permission. Removing a grant prevents further use of that permission.

For an enrolled step, omitting `--assigned-paths` assigns the repository's lowercase `docs/` folder. Give concurrent writers distinct files or subfolders, such as `--assigned-paths "docs/design/movement.md"` or `--assigned-paths "docs/design"`. A folder covers everything inside it, with or without a final `/`. A file covers only itself. End the path with `/` if a new documentation folder has a dot in its name. Use literal paths. An explicitly empty assignment stays read-only. Check for `docs_only` and the effective paths in the admission response before writing.

The role can create and edit regular, non-executable Markdown (`.md`) and plain-text (`.txt`) documents. Keep agent instructions, policies, workflows, automation and other machine inputs out of scope. Linked files, deletes, renames and commits are outside this permission. Keep machine-consumed material outside the prose directory, including any project-specific control files the harness cannot recognize.

The CLI evaluates Git evidence at record and handoff time. A disallowed change fails the check for the whole turn. This retrospective check cannot prevent a shell write, detect an edit restored before inspection or observe untracked files excluded by Git. Use an isolated checkout and filesystem permissions when prevention is required.

### Supervised handoff

From the RealityRode checkout, admit one ticket against the target repository. Reuse the session and workflow IDs for all seven roles. The producer records the approved brief, checks, dependencies, budget and assigned paths. Before each handoff, record a passing turn within the assignment. The Git commit, staged changes and working files must still match that record. An empty assignment is read-only, and the admission, handoff and rework replies say so. A handoff clears the assigned paths unless you pass `--assigned-paths` for the next step. Project paths such as `data/` and `traces/` need explicit grants just like other files.

```powershell
$game = '<path to your game checkout>'
$session = 'dash-pilot-01'
$workflowRun = 'dash-pilot-run-01'
python -B -m pipeline.session_hook admit --session $session --task "<approved ticket>" --workflow game-delivery --workflow-run-id $workflowRun --assigned-paths "docs/brief.md" --repo $game --org studio-sandbox
python -B -m pipeline.session_hook record --session $session --actions "read_file" --outcome passed --shell-ran --assigned-paths "docs/brief.md" --repo $game --org studio-sandbox
python -B -m pipeline.session_hook handoff --session $session --text "<decisions, evidence, open questions and next checks>" --assigned-paths "docs/design.md" --repo $game --org studio-sandbox
```

Each workflow session advances through producer, game designer, gameplay engineer, UI/effects artist, QA tester, reviewer and security reviewer. Keep each turn to the active role’s ticket. When the routing suggestion meets its confidence threshold, `--auto-role` creates a standalone single-role ticket. Otherwise it starts a producer workflow. Use explicit `--workflow game-delivery` admission for the supervised seven-stage handoff. Re-admission does not change an active studio role. Role and path changes require handoff or rework. A failed verification needs a passing rerun before handoff.

QA and either reviewer may return a defect to the producer for bounded rework.

```powershell
python -B -m pipeline.session_hook rework --session $session --reason "<defect and evidence>" --target-role role-producer --assigned-paths "docs/design.md" --repo $game --org studio-sandbox
```

The director decides whether to retry or stop after defects. After rework, rebuild and rerun affected and integrated checks against the new revision. Set the record outcome and shell flag to match checks actually run. Completion after security review records the director-decision boundary. The director reviews the exact candidate and evidence, resolves creative ambiguity and decides acceptance. Agents cannot merge, upload to a store, publish externally or release a build.

To reproduce the dashboard view, set `PYTHONPATH` to every `packages/*/src` directory and export outside the checkout.

```powershell
python -B -m pipeline.export_ui --org studio-sandbox --out "$HOME\reality-rode\output\studio-sandbox"
```

Reproduce CLI checks with `python -B -m pytest -q packages/pipeline/tests/test_game_studio_org.py packages/pipeline/tests/test_orgs_cli.py`, `python -B -m pytest -q packages/pipeline/tests/test_studio_handoff.py` and `python -B -m pipeline.ci_gate`. The latest CLI pilot blocked all seven premature handoffs, advanced on seven recorded passes, covered 23 routing cases and reported 117/117 evals. The Unity runner separately passed four scripted trials across 360 frames. The local comparison CLI can freeze a 36-slot plan, validate operator receipts, prepare blind reviews and score submitted evidence. Eight default Evals entries cover offline validator controls only. The actual pilot, holdout validation, remaining live controls, blind acceptance, player observations, cost and review-time results remain outstanding.
