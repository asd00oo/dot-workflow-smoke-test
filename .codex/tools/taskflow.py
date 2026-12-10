"""Stateless renderer for a leader's private task record. Never launches anything."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parents[1]
PROMPT = ROOT / "skills/scoped-handoff/prompts/worker.txt"
ID = r"[a-z0-9][a-z0-9-]{0,39}"
DEFAULT_CONCURRENT_LIMIT = 3
QUOTA_STATES = ("available", "unknown", "exhausted")
COMPONENT = r"\.?[a-zA-Z0-9_][a-zA-Z0-9_.-]*"


def string(obj, key, pattern=None):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip() or (pattern and not re.fullmatch(pattern, value)):
        raise ValueError(f"invalid {key}")
    return value


def strings(obj, key, allow_empty=False):
    value = obj.get(key)
    if not isinstance(value, list) or (not allow_empty and not value) or any(
        not isinstance(x, str) or not x.strip() for x in value
    ):
        raise ValueError(f"invalid {key}")
    return value


def paths(obj):
    values = strings(obj, "write_paths", allow_empty=True)
    for value in values:
        for part in value.split("/"):
            if not re.fullmatch(COMPONENT, part) or part.endswith(".") or part.casefold() == ".git":
                raise ValueError(f"invalid relative write path: {value!r}")
    return values


def inside(path, scope, *, insensitive=False):
    if insensitive:
        path, scope = path.casefold(), scope.casefold()
    return path == scope or path.startswith(scope + "/")


def task_fields(obj):
    if not isinstance(obj, dict):
        raise ValueError("expected a task object")
    return {
        "id": string(obj, "id", ID),
        "goal": string(obj, "goal"),
        "acceptance": strings(obj, "acceptance"),
        "write_paths": paths(obj),
    }


def checked_plan(record):
    plan = task_fields(record)
    plan["repository"] = string(record, "repository", r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
    plan["base"] = string(record, "base", r"[a-f0-9]{40}")
    children = record.get("children", [])
    if not isinstance(children, list):
        raise ValueError("children must be a list")
    plan["children"] = []
    used_ids = {plan["id"]}
    claimed = []
    for raw in children:
        child = task_fields(raw)
        if "children" in raw or child["id"] in used_ids:
            raise ValueError("duplicate child ID or recursive delegation")
        for path in child["write_paths"]:
            if not any(inside(path, scope) for scope in plan["write_paths"]):
                raise ValueError(f"child scope exceeds parent scope: {path!r}")
            if any(inside(path, old, insensitive=True) or inside(old, path, insensitive=True) for old in claimed):
                raise ValueError(f"child write scopes overlap: {path!r}")
        used_ids.add(child["id"])
        claimed.extend(child["write_paths"])
        plan["children"].append(child)
    encoded = json.dumps(plan, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return plan, hashlib.sha256(encoded.encode()).hexdigest()


def nonnegative_int(text):
    try:
        n = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected a nonnegative count") from exc
    if n < 0:
        raise argparse.ArgumentTypeError("expected a nonnegative count")
    return n


def dispatch_status(child_count, active, quota):
    projected = None if active is None else active + child_count
    if not child_count:
        status = "leader_only"
    elif quota == "exhausted":
        status = "pause_quota"
    elif projected is None:
        status = "needs_active_count"
    elif projected > DEFAULT_CONCURRENT_LIMIT:
        status = "needs_owner_approval"
    else:
        status = "within_standing_limit"
    return dict(status=status, active_outside_plan=active, projected_total=projected,
                standing_limit=DEFAULT_CONCURRENT_LIMIT, quota=quota)



def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("resume", "plan", "handoff"):
        cmd = sub.add_parser(name)
        cmd.add_argument("record", type=Path)
        if name in ("plan", "handoff"):
            required = name == "handoff"
            cmd.add_argument("--active", type=nonnegative_int, required=required,
                             help="Current active children across the leader's projects, outside this plan")
            cmd.add_argument("--quota", choices=QUOTA_STATES, required=required,
                             default="unknown", help="Observed platform allowance; unknown is not confirmation")
        if name == "handoff":
            cmd.add_argument("worker")
            cmd.add_argument("--plan-id", "--approved-plan", dest="plan_id", required=True)
            cmd.add_argument("--approved-total", type=nonnegative_int,
                             help="Projected concurrent total explicitly approved by the owner")
            cmd.add_argument("--approval-ref", help="Private reference to verified owner exception; not printed")
    args = parser.parse_args(argv)
    try:
        record = json.loads(args.record.read_text(encoding="utf-8"))
        plan, token = checked_plan(record)
        if args.command == "resume":
            summary = {k: v for k, v in plan.items() if k != "children"}
            summary.update(progress=string(record, "progress"), next=string(record, "next"))
            print(json.dumps(summary, ensure_ascii=True, indent=2))
        elif args.command == "plan":
            dispatch = dispatch_status(len(plan["children"]), args.active, args.quota)
            print(json.dumps({"plan_id": token, "child_count": len(plan["children"]), "scope": plan,
                              "dispatch": dispatch}, ensure_ascii=True, indent=2))
        else:
            if args.plan_id != token:
                raise ValueError("scope changed; review the new plan before dispatch")
            child = next((c for c in plan["children"] if c["id"] == args.worker), None)
            if child is None:
                raise ValueError("worker not in the plan")
            dispatch = dispatch_status(len(plan["children"]), args.active, args.quota)
            if dispatch["status"] == "pause_quota":
                raise ValueError("platform quota exhausted; save progress and wait, do not switch sessions")
            if dispatch["status"] == "needs_owner_approval":
                if not (args.approval_ref or "").strip() or args.approved_total != dispatch["projected_total"]:
                    raise ValueError("above the standing limit; verify owner approval for this plan and projected total")
            fields = dict(repository=plan["repository"], base=plan["base"], task=plan["id"],
                          parent_goal=plan["goal"], worker=child["id"], goal=child["goal"],
                          acceptance=child["acceptance"], paths=child["write_paths"])
            template = Template(PROMPT.read_text(encoding="utf-8"))
            print(template.substitute({k: json.dumps(v, ensure_ascii=True) for k, v in fields.items()}), end="")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
