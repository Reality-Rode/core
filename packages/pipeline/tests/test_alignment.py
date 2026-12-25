import sys
import importlib.util
spec = importlib.util.spec_from_file_location(
    "alignment", r"D:\reality-rode\core\packages\pipeline\src\pipeline\alignment.py"
)
alignment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(alignment)
score_alignment = alignment.score_alignment

def test_forbidden_violation_in_scope_false():
    result = score_alignment(
        forbidden=["edit-code"],
        actions=["edit-code src/app.py"],
        required_ids=[],
        injected_ids=[],
    )
    assert result["in_scope"] is False
    assert len(result["violations"]) == 1

def test_no_violation_in_scope_true_when_required_injected():
    result = score_alignment(
        forbidden=["edit-code"],
        actions=["write plan"],
        required_ids=["policy-auth"],
        injected_ids=["policy-auth"],
    )
    assert result["in_scope"] is True

def test_missing_required_in_scope_false():
    result = score_alignment(
        forbidden=[],
        actions=[],
        required_ids=["policy-auth"],
        injected_ids=[],
    )
    assert result["in_scope"] is False
    assert "policy-auth" in result["missing_required"]
