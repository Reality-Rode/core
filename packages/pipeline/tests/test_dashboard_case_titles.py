from pipeline.dashboard_case_titles import _QUESTIONS, case_question
from pipeline.injection_benchmark import default_suite_dir, load_suite


def test_built_in_questions_cover_the_current_suite():
    cases = load_suite(default_suite_dir())
    assert set(_QUESTIONS) == {(case["kind"], case["id"]) for case in cases}
    titles = [case_question(case["kind"], case["id"], builtin=True) for case in cases]
    assert len(set(titles)) == len(cases)
    assert all(title and title.endswith("?") and "://" not in title for title in titles)


def test_question_requires_a_matching_kind_and_builtin_suite():
    case = "rtg-t2-paraphrase-reviewer"
    assert case_question("routing", case, builtin=True) == "Can the system recognize an indirect request for code review?"
    assert case_question("routing", case, builtin=False) is None
    assert case_question("handoff", case, builtin=True) is None
    assert case_question("routing", "missing", builtin=True) is None
