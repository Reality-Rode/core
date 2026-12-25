"""Offline flow: knowledge consult → harness → metrics → closed loop."""

from pathlib import Path

from pipeline.flow import close_loop_on_miss, find_knowledge_dir, run_flow


def test_find_corpus():
    d = find_knowledge_dir()
    assert (d / "policy-auth.md").exists()


def test_knowledge_backed_eval():
    payload = run_flow()
    results = {r.task: r for r in payload["results"]}
    assert results["oauth auth"].passed
    assert results["zzzz-unknown-topic"].passed  # expected miss, SOR miss matches
    used = [c for c in payload["consults"] if c.used]
    unused = [c for c in payload["consults"] if not c.used]
    assert used and unused
    dash = payload["dashboard"]
    assert "retrospective_catch_rate" in dash
    assert "correlation_scatter" in dash


def test_closed_loop_improves_catch(tmp_path: Path):
    payload = run_flow(tasks=["oauth auth"])
    loop = close_loop_on_miss(
        task_id="brand-new-task",
        evals=payload["evals"],
        prods=payload["prods"],
        dest_dir=tmp_path / "proposals",
        eval_jsonl=tmp_path / "new.jsonl",
    )
    assert Path(loop["proposal"]).exists()
    assert "tags:" in Path(loop["proposal"]).read_text(encoding="utf-8")
    assert loop["after_catch"] > loop["before_catch"]
