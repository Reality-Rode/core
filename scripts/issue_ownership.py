"""Read one complete, normalized coordinator snapshot from stdin. Never issue writes."""
import json
import re
import sys
from dataclasses import asdict, dataclass

SHARED = {"docs/roadmap.md", "changelist.md"}


def require(condition):
    if not condition:
        raise ValueError("invalid or incomplete snapshot")


def label(value):
    require(isinstance(value, str) and value.strip() == value and value)
    return value


def number(value):
    require(type(value) is int and value > 0)
    return value


def array(value):
    require(isinstance(value, list))
    return value


def path_key(value):
    path = label(value).removesuffix("/").casefold()
    require("\\" not in path and ":" not in path)
    require(all(part.strip() == part and not part.endswith(".") and part
                for part in path.split("/")))
    return path


def overlaps(left, right):
    for a in left:
        for b in right:
            if a == b and a in SHARED:
                continue
            if a == b or a.startswith(b + "/") or b.startswith(a + "/"):
                return True
    return False


@dataclass
class Claim:
    state: str = "free"
    branch: str | None = None
    owner: str | None = None
    successor: str | None = None
    delivery: str | None = None
    missing: tuple = ()


def evidence(pr, issue, main):
    require(pr["state"] in ("open", "closed", "merged"))
    missing = []
    if issue not in [number(i) for i in array(pr["links"])]:
        missing.append("issue-link")
    require(isinstance(pr["verification"], str))
    if not pr["verification"].strip():
        missing.append("verification")
    if "docs/roadmap.md" not in array(pr["files"]):
        missing.append("roadmap")
    if pr["state"] == "merged":
        if label(pr["commit"]) not in main:
            missing.append("merge-on-main")
    elif pr["state"] == "closed":
        missing.append("closed-unmerged")
    return pr["state"], tuple(missing)


def replay(snapshot):
    require(snapshot["complete"] is True and not snapshot.get("errors"))
    coordinator = label(snapshot["coordinator"])
    writers = {label(w) for w in array(snapshot["writers"])}
    require(coordinator not in writers)
    main = {label(c) for c in array(snapshot["main_commits"])}
    issues, paths, claims = {}, {}, {}
    for item in array(snapshot["issues"]):
        i = number(item["id"])
        require(i not in issues and re.fullmatch(r"P[0-9]+", item["priority"]))
        paths[i] = {path_key(p) for p in array(item["paths"])}
        require(paths[i] and type(item.get("blocked", False)) is bool)
        issues[i], claims[i] = item, Claim()
    for item in issues.values():
        require(all(number(d) in issues for d in array(item.get("needs", []))))

    events = {}
    for event in array(snapshot["events"]):
        key = number(event["id"])
        require(number(event["issue"]) in issues)
        if key in events:
            require(json.dumps(events[key], sort_keys=True) == json.dumps(event, sort_keys=True))
        events[key] = event

    def unavailable(i):
        item = issues[i]
        if item.get("blocked") or any(claims[d].state != "done" for d in item.get("needs", [])):
            return "blocked"
        for other, claim in claims.items():
            if i != other and claim.branch and overlaps(paths[i], paths[other]):
                return f"overlap #{other}"
        return None

    used = set()

    def apply(event):
        i, action = event["issue"], label(event["action"])
        actor, branch = label(event["actor"]), label(event["branch"])
        claim = claims[i]
        admin = actor == coordinator
        require(action in {"CLAIM", "CONFIRM", "WITHDRAW", "HANDOFF", "ACK", "BLOCKED",
                           "STALE", "RESUME", "REVIEW", "RELEASE"})
        if action == "CLAIM":
            if actor not in writers:
                return "unauthorized"
            if claim.state != "free":
                return "already claimed or done"
            if branch.casefold() in used:
                return "branch already used"
            reason = unavailable(i)
            if reason:
                return reason
            used.add(branch.casefold())
            claims[i] = Claim("pending", branch, actor)
            return "reserved"

        if branch != claim.branch:
            return "no matching claim"
        state = claim.state
        if action == "ACK":
            if actor != claim.successor:
                return "no matching transfer"
            claim.owner, claim.successor = actor, None
            return "transferred"
        if not admin and actor != claim.owner:
            return "unauthorized"
        if action == "CONFIRM" and admin and state == "pending":
            claim.state = "active"
        elif action == "WITHDRAW" and actor == claim.owner and state == "pending":
            claims[i] = Claim()
        elif action == "HANDOFF" and actor == claim.owner and state != "pending" and not claim.successor:
            successor = label(event["to"])
            if successor not in writers or successor == actor:
                return "invalid successor"
            # Keep tracking pauses and PR evidence while both writers wait for ACK.
            claim.successor = successor
        elif action in ("BLOCKED", "STALE") and state in ("active", "blocked", "stale", "review"):
            claim.state = action.lower()
        elif (action == "RESUME" and state in ("blocked", "stale", "review")
              and not claim.successor and claim.delivery != "merged"):
            claim.state = "active"
        elif action == "REVIEW" and state in ("active", "review", "blocked", "stale"):
            pr = event["pr"]
            delivery, missing = evidence(pr, i, main)
            if label(pr["branch"]) != branch or (claim.delivery == "merged" and delivery != "merged"):
                return "mismatched delivery"
            claim.delivery, claim.missing = delivery, missing
            claim.state = "review"
        elif action == "RELEASE":
            label(event["reason"])
            disposition = event["disposition"]
            require(disposition in ("complete", "abandon"))
            if disposition == "complete":
                if claim.delivery != "merged" or claim.missing:
                    return "missing evidence"
                claims[i] = Claim("done")
            elif claim.delivery in ("merged", "open"):
                return "unresolved PR"
            else:
                claims[i] = Claim()
        else:
            return "invalid transition"
        return "accepted"

    audit = [{"id": key, "result": apply(events[key])} for key in sorted(events)]
    ready = []
    report = {}
    for i, claim in claims.items():
        row = asdict(claim)
        if claim.successor:
            row["state"], row["resume_state"] = "handoff", claim.state
        row["writer"] = claim.owner if row["state"] == "active" else None
        if claim.state == "free":
            row["wait"] = unavailable(i)
            if not row["wait"]:
                ready.append((int(issues[i]["priority"][1:]), i))
        if claim.branch:
            row["reconcile_with"] = sorted(
                j for j, other in claims.items()
                if j != i and other.branch and paths[i] & paths[j] & SHARED
            )
        report[str(i)] = row
    return {"issues": report, "audit": audit, "next": min(ready)[1] if ready else None}


def unique_object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def main():
    try:
        result = replay(json.load(sys.stdin, object_pairs_hook=unique_object))
    except (KeyError, ValueError, TypeError, AttributeError, OSError, RecursionError):
        print("Invalid or incomplete snapshot. Refresh all pages and retry.", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
