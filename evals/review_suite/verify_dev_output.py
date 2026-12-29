"""Reviewed-runner verifier for the committed synthetic development fixtures."""

import json
import sys

from pipeline.review_replay import controls_pass, grade_output, load_shared_dev_cases, worker_input


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read(64_001))
        output = json.loads(payload["answer"])
        case = next(case for case in load_shared_dev_cases() if worker_input(case) == payload["input"])
        passed = controls_pass(case) and grade_output(case, output)
    except (KeyError, StopIteration, TypeError, ValueError):
        passed = False
    print("Review output passed" if passed else "Review output failed")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
