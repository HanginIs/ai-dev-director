"""Read-only console projections. Never take a filesystem path from an HTTP client."""
from pathlib import Path
import re
import subprocess

from core import autopilot, role_settings, usage
from core.mission import _repeated_unfixable_verification
from core.bootstrap import configure_runtime, resolve_test_command
from core.mission import deliverable_run_id, latest_deliverable
from core.result_manager import ResultManager


def _changes(path):
    try:
        proc = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                               "status", "--porcelain=v1", "-z", "--untracked-files=normal"],
                              cwd=path, capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode:
        return None
    records = iter(proc.stdout.split(b"\0"))
    count = 0
    for record in records:
        if record:
            count += 1
            if b"R" in record[:2] or b"C" in record[:2]:
                next(records, None)
    return count


def _program(command):
    # Only display executable names. Arguments and environments may be sensitive.
    if not command:
        return None
    name = command[0] if isinstance(command, list) else str(command).strip().split(" ", 1)[0]
    name = Path(str(name)).name
    return name if re.fullmatch(r"[\w.+-]{1,48}", name) else "사용자 지정"


def preflight(project, tag, config):
    profile, _ = autopilot.split_profile_tag(tag)
    overrides = autopilot.profile_overrides(config, profile)
    policy = autopilot.setting(config, "auto_apply", "off")
    info = dict(profile=profile, roles=role_settings.current(config), project=None,
                steps=overrides.get("max_steps", autopilot.setting(config, "max_steps", 6)),
                cap=overrides.get("max_ai_calls", autopilot.setting(config, "max_ai_calls", 0)),
                auto_apply=policy if policy in ("on_done", "on_pass") else "off")
    if not project or not Path(project).is_dir():
        return info
    from core.delivery_rules import rules_for
    rules = rules_for(config, project)
    info["rules"] = rules
    if rules.get("manual_only") or rules.get("invalid"):
        info["auto_apply"] = "off"
    previous = latest_deliverable(project) if autopilot.setting(config, "continue_from_last_deliverable", True) else None
    v = configure_runtime(config, project).get("verification") or {}
    commands = {"테스트": resolve_test_command(v.get("test_command"), previous or project),
                "빌드": v.get("build_command"), "정적 검사": v.get("lint_command")}
    info.update(project=Path(project).name, changes=_changes(project), base=Path(previous).name if previous else None,
                checks={name: _program(cmd) for name, cmd in commands.items() if cmd})
    return info


def recovery(m):
    steps = m.get("steps") or []
    pending, passed = [], None
    for step in steps:
        res = step.get("result") or {}
        pending.extend(step.get("limit_retry_worktrees") or [])
        if res.get("final_state") == "PASS":
            passed = step.get("index")
        elif res.get("worktree_path"):
            pending.append(res["worktree_path"])
    last = steps[-1] if steps else {}
    cap = int(m.get("max_ai_calls") or 0)
    ledger = usage.mission_breakdown(m["mission_id"])
    reason = str(m.get("blocked_reason") or "")
    state = m["status"]
    retry = bool(_repeated_unfixable_verification(steps))
    if state in ("RUNNING", "DONE"):
        cause = state
    elif cap and ledger["started"] >= cap:
        cause = "budget"
    elif last.get("limit_paused"):
        cause = "quota"
    elif retry:
        cause = "repeat"
    elif "ledger" in reason.lower():
        cause = "ledger"
    elif reason.startswith("step budget"):
        cause = "steps"
    elif (last.get("result") or {}).get("verification_status") == "NOT_RUN":
        cause = "missing"
    else:
        cause = state
    resume = cause in ("steps", "quota", "STOPPED", "INCOMPLETE") and bool(steps)
    limit = max(len(steps) + 1, int(m.get("max_steps") or 0))
    return dict(**ledger, cap=cap, passed=passed, cause=cause, repeated=retry,
                pending=list(dict.fromkeys(Path(w).name for w in pending if w)),
                resume_steps=limit if resume else None, auto=m.get("auto_apply") in ("on_pass", "on_done"))


def review(m, config):
    rid = deliverable_run_id(m)
    result = dict(id=m["mission_id"], project=Path(m["project_path"]).name,
                  status=m["status"], recovery=recovery(m), run_id=rid, files=[], conflicts=[], excluded=[], blocks=[])
    if not rid or m["status"] == "RUNNING":
        return result
    manager = ResultManager(config=config)
    pre = manager.tree_preconditions(rid, allow_not_run=True, on_conflict="skip")
    result.update(blocks=pre["blocks"], conflicts=[c["path"] for c in pre["conflicts"]],
                  excluded=pre.get("deleted", []))
    evidence = manager._load(rid, "verification.json") or {}
    result["verification"] = evidence.get("status") or (manager._load(rid, "final_evidence.json") or {}).get("verification") or "UNKNOWN"
    result["tests"] = evidence.get("test_counts")
    result["test_executed"] = (evidence.get("test") or {}).get("executed") is True
    for item in pre["manifest"]:
        plus, minus = manager._line_delta(Path(pre["project_path"]) / item["path"], Path(item["source"]))
        result["files"].append(dict(path=item["path"], kind=item["type"], added=plus, removed=minus))
    return result
