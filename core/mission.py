"""Goal-oriented missions (HEAD proxy autonomy).

One user request becomes a MISSION. HEAD turns it into milestone ORDERs; each ORDER runs through the normal
pipeline (worktree -> Builder -> Director tests -> independent Reviewer -> HEAD) and every new milestone starts
from a private snapshot of the latest PASSED milestone's worktree. After each milestone HEAD re-plans from the
real evidence until the goal is DONE, BLOCKED on a delegated exception (money / credentials / irreversible
external action), or the step budget is spent. The user's project is never modified; the deliverable is the
final worktree. Missions are persisted so a restart continues where it stopped.
"""
import json
import os
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from core import autopilot
from core.file_lock import advisory_file_lock
from core.state_machine import State, TERMINAL_STATES
from schemas.order import OrderSchema

END_STATES = {"DONE", "BLOCKED", "INCOMPLETE", "FAILED"}


def _now() -> str:
    return datetime.utcnow().isoformat()


def default_mission_dir() -> Path:
    """Next to the DB, so test isolation (TEST_DB_PATH) also isolates missions."""
    from core.db_path import get_db_path
    return get_db_path().parent / "missions"


class MissionStore:
    def __init__(self, base: Optional[Path] = None):
        self.base = Path(base or default_mission_dir())

    def _path(self, mission_id: str) -> Path:
        return self.base / f"{mission_id}.json"

    def lock(self):
        # Only JSON read/modify/write operations are serialized. Never hold this
        # across a provider call, notification or project file operation.
        return advisory_file_lock(self.base / ".missions.lock", blocking=True)

    def save(self, mission: Dict[str, Any], force: bool = False) -> None:
        with self.lock():
            self._save_locked(mission, force)

    def _save_locked(self, mission: Dict[str, Any], force: bool = False) -> None:
        """A stop request written by the operator (status STOPPED on disk) survives every save from the mission
        thread, whatever status its in-memory copy holds (it used to survive only a RUNNING copy, so a mission that
        finished its step after the stop overwrote it with DONE). Only reopen() (force=True) may clear it."""
        if not force and mission.get("status") != "STOPPED":
            current = self.load(mission["mission_id"])
            if current and current.get("status") == "STOPPED":
                mission["status"] = "STOPPED"
                mission["blocked_reason"] = current.get("blocked_reason")
                mission["stopped_at"] = current.get("stopped_at")
        mission["updated_at"] = _now()
        self.base.mkdir(parents=True, exist_ok=True)
        # one temp file per save: the mission thread and the console can save the same mission at the same moment
        tmp = self._path(mission["mission_id"]).with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_text(json.dumps(mission, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        os.replace(tmp, self._path(mission["mission_id"]))

    def load(self, mission_id: str) -> Optional[Dict[str, Any]]:
        p = self._path(mission_id)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def all(self) -> List[Dict[str, Any]]:
        if not self.base.exists():
            return []
        out = []
        for p in sorted(self.base.glob("MSN-*.json")):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return out

    def by_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        for m in self.all():
            if any(s.get("run_id") == run_id for s in m.get("steps", [])):
                return m
        return None


def _same_path(a: str, b: str) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except (OSError, ValueError):
        return str(a).lower() == str(b).lower()


def _git_out(cwd: str, *args: str) -> Optional[str]:
    import subprocess
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def _project_unchanged_since(project_path: str, worktree: str) -> bool:
    """True only when the project's HEAD is still the commit the deliverable's chain of milestones started from.
    Anything else (new commits, an unreadable chain, a folder that is not a repository) means the deliverable may
    be older than the project, and building on it would quietly undo the newer work."""
    try:
        from core.result_manager import ResultManager
        origin = ResultManager().origin_ref(Path(worktree).name)
    except Exception:
        return False
    if not origin:
        return False
    started_at = _git_out(project_path, "rev-parse", f"{origin}^")
    head = _git_out(project_path, "rev-parse", "HEAD")
    return bool(started_at and head and started_at == head)


def latest_deliverable(project_path: str, store: Optional["MissionStore"] = None) -> Optional[str]:
    """The worktree a follow-up mission on this project continues from, or None to start from the project itself.

    Only a deliverable that passed review and verification (never a failed attempt a stopped mission left behind),
    that was not already applied to the project, and whose starting commit is still the project's HEAD qualifies.
    Otherwise the project is the newer, safer starting point."""
    store = store or MissionStore()
    found = []
    for m in store.all():
        wt = m.get("base_worktree")
        if not wt or not _same_path(m.get("project_path", ""), project_path) or m.get("status") == "RUNNING":
            continue
        if not Path(wt).is_dir() or not deliverable_run_id(m):
            continue
        if (m.get("applied") or {}).get("status") == "applied":
            continue
        found.append(m)
    found.sort(key=lambda m: m.get("updated_at", ""))
    if not found or not _project_unchanged_since(project_path, found[-1]["base_worktree"]):
        return None
    return found[-1]["base_worktree"]


# pytest: 4 = usage error (e.g. the tests/ path does not exist), 5 = no tests collected; shells: 126/127 = the
# command cannot run or does not exist. The verification command is the Director's, so a Builder cannot fix these.
UNFIXABLE_VERIFY_EXITS = {4, 5, 126, 127}


NO_VERIFICATION_HINT = ("검증 안 함: 이 프로젝트에는 Director가 실행할 검증 명령이 없어 테스트가 실행되지 않았습니다. "
                        "테스트 증거가 필요한 작업이면 config.local.yaml의 projects에 이 프로젝트의 test_command를 "
                        "등록한 뒤 다시 실행하세요.")


def _not_verified(result: Optional[Dict[str, Any]]) -> bool:
    return (result or {}).get("verification_status") == "NOT_RUN"


def _unfixable_verification(result: Dict[str, Any]) -> Optional[str]:
    if not result or result.get("final_state") == State.PASS:
        return None
    code, command = result.get("verify_exit"), result.get("verify_command")
    if command and code in UNFIXABLE_VERIFY_EXITS:
        return f"{command} (exit {code})"
    return None


def _repeated_unfixable_verification(steps: List[Dict[str, Any]]) -> Optional[str]:
    if len(steps) < 2:
        return None
    last, before = (_unfixable_verification(s.get("result") or {}) for s in (steps[-1], steps[-2]))
    if not last or last != before:
        return None
    return (f"the verification command failed the same way on two milestones in a row: {last}. No Builder can fix "
            "the Director's own verification command; set this project's test command in config.local.yaml "
            "(projects -> verification -> test_command) and start the mission again")


def deliverable_run_id(mission: Dict[str, Any]) -> Optional[str]:
    """The run whose worktree is the mission's deliverable (the last PASSED milestone)."""
    base = mission.get("base_worktree")
    for step in reversed(mission.get("steps", [])):
        res = step.get("result") or {}
        if res.get("final_state") == State.PASS and (not base or res.get("worktree_path") == base) and step.get("run_id"):
            return step["run_id"]
    return None


def _pid_alive(pid) -> bool:
    if not pid:
        return False
    try:
        import psutil
        return psutil.pid_exists(int(pid))
    except Exception:
        return False


class MissionRunner:
    def __init__(self, orchestrator_factory: Callable[[], Any], store: Optional[MissionStore] = None,
                 notify: Optional[Callable[..., None]] = None):
        self.factory = orchestrator_factory
        self.store = store or MissionStore()
        self.notify = notify or (lambda text, run_id=None, role="SYSTEM": None)

    # ------------------------------------------------------------------ lifecycle
    def create(self, project_path: str, goal: str, first_order: OrderSchema, config: Optional[dict] = None,
               notes: Optional[List[str]] = None, base_worktree: Optional[str] = None, profile: Optional[str] = None,
               source: str = "chat", request_id: Optional[str] = None, auto_apply: Optional[str] = None) -> Dict[str, Any]:
        if base_worktree is None and autopilot.setting(config, "continue_from_last_deliverable", True):
            base_worktree = latest_deliverable(project_path, self.store)
        knobs = autopilot.profile_overrides(config, profile)
        policy = auto_apply if auto_apply is not None else autopilot.setting(config, "auto_apply", "off")
        from core.delivery_rules import rules_for
        rules = rules_for(config or {}, project_path)
        if rules.get("manual_only") or rules.get("invalid"):
            policy = "off"
        if policy not in ("off", "on_pass", "on_done"):
            self.notify("자동 반영 설정을 확인할 수 없어 수동 반영으로 시작합니다.")
            policy = "off"
        mission = {
            "mission_id": "MSN-" + datetime.now().strftime("%y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:8].upper(),
            "project_path": str(project_path), "goal": goal, "status": "RUNNING",
            "created_at": _now(), "updated_at": _now(),
            "max_steps": int(knobs.get("max_steps", autopilot.setting(config, "max_steps", 6))),
            "max_consecutive_failures": int(knobs.get("max_consecutive_failures", autopilot.setting(config, "max_consecutive_failures", 3))),
            "profile": profile, "source": source, "request_id": request_id,            # None: the config budgets as they are
            # off | on_done | on_pass: whether the finished deliverable is applied to the project automatically
            "auto_apply": policy,
            # every AI call of the mission counts, failed ones too; 0 = no limit
            "max_ai_calls": int(knobs.get("max_ai_calls", autopilot.setting(config, "max_ai_calls", 0)) or 0),
            "base_worktree": base_worktree, "continued_from": base_worktree,
            "summary": "", "blocked_reason": None, "owner_pid": None, "applied": None,
            "steps": [{"index": 1, "order": first_order.model_dump(), "entry_notes": list(notes or []),
                       "run_id": None, "result": None}],
        }
        self.store.save(mission)
        return mission

    def run(self, mission_id: str) -> Dict[str, Any]:
        """Blocking mission loop. Safe to call again after a crash/restart: it continues from persisted state."""
        mission = self.store.load(mission_id)
        if not mission:
            raise ValueError(f"mission {mission_id} not found")
        mission["owner_pid"] = os.getpid()
        self.store.save(mission)
        from core import usage
        token = usage.begin_mission(mission_id, mission.get("max_ai_calls"))
        from core.process_runner import set_stop_guard
        set_stop_guard(lambda: self._stop_reason(mission_id))
        try:
            while mission["status"] == "RUNNING":
                try:
                    mission = self._advance(mission)
                except usage.LedgerBlocked as exc:
                    mission = self._finish(mission, "INCOMPLETE", blocked=str(exc), allow_apply=False)
                fresh = self.store.load(mission_id)
                if fresh and fresh.get("status") == "STOPPED":      # the operator pressed 작업 정지 during this step
                    mission = fresh
                    break
        finally:
            usage.end_mission(token)
            set_stop_guard(None)
            latest = self.store.load(mission_id) or mission
            # Only close the run after its worker has returned: releasing BUSY
            # while the worker is still writing would allow overlapping runs.
            from core.state_machine import StateMachine
            finalize_stopped_runs(latest, StateMachine())
            latest["owner_pid"] = None
            self.store.save(latest)
        return self.store.load(mission_id)

    def _stop_reason(self, mission_id: str) -> Optional[str]:
        """Why this mission was stopped by the operator, or None while it is not."""
        current = self.store.load(mission_id)
        if current and current.get("status") == "STOPPED":
            return current.get("blocked_reason") or "stopped"
        return None

    def grant_calls(self, mission_id: str, project: str, extra: int) -> int:
        """Explicit operator-only grant. Never re-enable automatic delivery."""
        from core import usage
        with self.store.lock():
            m = self.store.load(mission_id)
            if not m or not _same_path(m["project_path"], project) or m["status"] != "INCOMPLETE":
                raise ValueError("같은 프로젝트에서 중단된 미션만 연장할 수 있습니다.")
            cap = int(m.get("max_ai_calls") or 0)
            if cap <= 0 or extra <= 0 or usage.mission_totals(mission_id)["calls"] != cap:
                raise ValueError("설정된 AI 호출 한도를 소진한 경우에만 추가할 수 있습니다.")
            m.setdefault("call_grants", []).append(dict(at=_now(), before=cap, after=cap + extra))
            m.update(max_ai_calls=cap + extra, auto_apply="off")
            self.store._save_locked(m)
            return cap + extra

    def reopen(self, mission_id: str) -> Optional[Dict[str, Any]]:
        """A BLOCKED/INCOMPLETE mission continues (e.g. after the user approved the blocking run)."""
        mission = self.store.load(mission_id)
        if not mission or mission["status"] == "DONE":
            return mission
        mission["status"], mission["blocked_reason"] = "RUNNING", None
        mission["stopped_at"] = None
        self.store.save(mission, force=True)
        return mission

    # ------------------------------------------------------------------ one step
    def _advance(self, mission: Dict[str, Any]) -> Dict[str, Any]:
        step = mission["steps"][-1]
        total = mission["max_steps"]
        # Planning can use the last call. Check before creating the next run or
        # retiring a paused run's evidence, even after a process restart.
        if not step.get("run_id") or step.get("limit_paused"):
            reason = self._budget_stop(mission)
            if reason:
                return self._finish(mission, "INCOMPLETE", blocked=reason, allow_apply=False)
        orch = self.factory()
        knobs = autopilot.profile_overrides(orch.config, mission.get("profile"))
        if knobs:                                              # the profile's budgets apply to every run of this mission
            orch.config.setdefault("autonomy", {}).update({k: v for k, v in knobs.items() if k != "max_steps"})
        if step.get("limit_paused") and mission.get("status") == "RUNNING":
            # Only a manual reopen makes a BLOCKED mission RUNNING. Keep the old
            # run/evidence, but don't re-read its terminal result indefinitely.
            step.setdefault("limit_retries", []).append(step.get("run_id"))
            prior_worktree = (step.get("result") or {}).get("worktree_path")
            if prior_worktree:
                step.setdefault("limit_retry_worktrees", []).append(prior_worktree)
            step["run_id"], step["result"], step["limit_paused"] = None, None, False
            self.store.save(mission)
        row = orch.sm.get_run(step["run_id"]) if step.get("run_id") else None
        # a recorded result goes stale when the run moved on afterwards (e.g. the user approved a blocked step)
        stale = step.get("result") is not None and row is not None and row["current_state"] != step["result"].get("final_state")
        if step.get("result") is None or stale:
            self._execute(orch, mission, step)
            step["result"] = self._evidence(orch, step["run_id"])
            self.store.save(mission)
            r = step["result"]
            self.notify(f"[미션 {step['index']}/{total}] 결과 {r['final_state']} - "
                        f"{self._one_line(r)}", run_id=step["run_id"])
            if _not_verified(r) and r["final_state"] != State.PASS and not mission.get("no_verification_notified"):
                # Said once, as soon as it is known: no ORDER can produce test evidence the Director never runs, so
                # the operator may want to stop here and register a command instead of spending the other steps.
                mission["no_verification_notified"] = True
                self.store.save(mission)
                self.notify(f"[미션 {step['index']}/{total}] {NO_VERIFICATION_HINT}", run_id=step["run_id"])
        if self._stop_reason(mission["mission_id"]):
            return self.store.load(mission["mission_id"])      # stopped: no planning, no next step
        result = step["result"]
        from core import usage
        error = usage.current_block(mission.get("mission_id"))
        if error:
            return self._finish(mission, "INCOMPLETE", blocked=error, allow_apply=False)
        limit = self._usage_limit_stop(result, orch, step.get("limit_provider"))
        if limit:
            step["limit_paused"], step["limit_provider"] = True, limit
            self.store.save(mission)
            return self._finish(mission, "BLOCKED", blocked=(
                f"USAGE_LIMIT: {limit} · 한도 중단 후 복구 확인이 필요합니다. "
                "한도가 풀리면 ‘이어서 진행’을 누르세요. 자동으로 재개하지 않습니다. "
                "미검수 작업본은 보존하며 마지막 통과 상태에서 같은 단계를 다시 실행합니다."))
        if result["final_state"] == State.PASS:
            step.pop("limit_provider", None)
            mission["base_worktree"] = result.get("worktree_path") or mission.get("base_worktree")
        elif result["final_state"] not in (State.FAIL, State.TIMEOUT):
            # Only a delegated exception (money / credentials / irreversible) or a security stop waits for the user;
            # any other halted milestone is treated as failed and HEAD re-plans (a new milestone gets a fresh worktree).
            detail = result.get("stop_detail") or ""
            treated = "FAIL (not a delegated exception; HEAD re-plans)"
            if step.get("operator_replan"):
                # The operator looked at the stop and sent it back to planning (e.g. a guard false positive that
                # was fixed). Nothing is approved or applied: the stopped run stays stopped, and the next
                # milestone's own Scope Guard checks every file again.
                treated = "FAIL (operator re-plan: " + str(step["operator_replan"])[:300] + "; HEAD re-plans)"
            elif autopilot.run_stop_needs_user(detail):
                if not (autopilot.head_decision_only(detail) and step.get("user_decision_review") != "ESCALATE"):
                    return self._finish(mission, "BLOCKED", blocked=detail or result["final_state"])
                # Second look as the user's proxy: only money, credentials, irreversible external actions or
                # security wait for the user. HEAD's verdict is recorded; if it escalates, the mission blocks.
                ok, why, source = autopilot.proxy_verdict(orch.head, (
                    "A milestone's final decision asked the user (USER_DECISION). Under the user's delegation only "
                    "payments/paid services, credentials, live-money trading, irreversible external actions or security "
                    "violations may go to the user. APPROVE if this can instead be resolved by re-planning the next "
                    "milestone (e.g. widening its scope or fixing a test fixture); ESCALATE only if it is truly one of "
                    "those categories."), {"stop_detail": detail[:4000], "scan_text": detail}, cwd=mission["project_path"])
                step["user_decision_review"] = "APPROVE" if ok else "ESCALATE"
                orch.sm.log_audit(step["run_id"], "ORCHESTRATOR", "MISSION_USER_DECISION_REVIEW",
                                  f"{source}: {'re-plan' if ok else 'escalate'} - {why}")
                if not ok:
                    self.store.save(mission)
                    return self._finish(mission, "BLOCKED", blocked=detail)
                treated = f"FAIL (USER_DECISION reviewed by {source} as not a delegated exception: {why[:300]}; HEAD re-plans)"
                self.notify(f"[미션 {step['index']}/{total}] 사용자 확인 요청을 HEAD가 재검토: 위임 예외(결제·자격증명·"
                            f"실자금·보안)가 아니므로 계획을 다시 세웁니다.", run_id=step["run_id"])
            result["treated_as"] = treated
            self.store.save(mission)

        # Reading the stored decision spends no calls. A capped mission can
        # finish from existing evidence, but requires explicit manual delivery.
        inline = self._inline_plan(orch, mission, step)
        reason = self._budget_stop(mission)
        if reason:
            if inline and str(inline.get("status")).upper() == "DONE" and reason.startswith("AI call budget used:"):
                return self._finish(mission, "DONE", summary=(inline.get("summary") or "") +
                                    " · 호출 한도에 도달해 수동 반영만 가능합니다.", allow_apply=False)
            return self._finish(mission, "INCOMPLETE", blocked=reason, allow_apply=False)
        plan = inline or self._plan(orch, mission)
        error = usage.current_block(mission.get("mission_id"))
        if error:
            return self._finish(mission, "INCOMPLETE", blocked=error, allow_apply=False)
        status = str(plan.get("status", "")).upper()
        if status == "DONE":
            return self._finish(mission, "DONE", summary=plan.get("summary") or plan.get("reason", ""))
        if status == "BLOCKED":
            return self._finish(mission, "BLOCKED", summary=plan.get("summary", ""), blocked=plan.get("reason", ""))
        if status != "CONTINUE":
            return self._finish(mission, "INCOMPLETE", summary=plan.get("summary", ""),
                                blocked=f"HEAD could not plan the next step: {plan.get('reason', '')}")
        if len(mission["steps"]) >= total:
            return self._finish(mission, "INCOMPLETE", summary=plan.get("summary", ""),
                                blocked=f"step budget ({total}) used; next step was: {plan['order'].get('goal', '')}")
        # A verification that fails for a reason no Builder can fix (pytest finding no tests, a missing command)
        # repeats on every milestone, whatever HEAD plans. Two in a row end the mission with the fix to make.
        stuck = _repeated_unfixable_verification(mission["steps"])
        if stuck:
            return self._finish(mission, "FAILED", summary=plan.get("summary", ""), blocked=stuck)
        # Consecutive failures end a mission - but an attempt HEAD chose to build on is progress, not a dead end
        # (the step budget still bounds the mission).
        streak, steps = 0, mission["steps"]
        for i in range(len(steps) - 1, -1, -1):
            res = steps[i].get("result") or {}
            if res.get("final_state") == State.PASS:
                break
            if i + 1 < len(steps) and steps[i + 1].get("builds_on_failed_attempt") == res.get("worktree_path"):
                break
            if i + 1 == len(steps) and plan.get("build_on_last_attempt") is True and res.get("worktree_path"):
                break
            streak += 1
        if streak >= mission["max_consecutive_failures"]:
            return self._finish(mission, "FAILED", summary=plan.get("summary", ""),
                                blocked=f"{streak} consecutive milestones failed")

        order = OrderSchema(**plan["order"])
        from core import usage
        usage.set_context(stage="ENTRY_REVIEW")
        builds_on = None
        attempt_wt = result.get("worktree_path")
        if (plan.get("build_on_last_attempt") is True and result["final_state"] != State.PASS
                and attempt_wt and Path(attempt_wt).is_dir()):
            # HEAD judged the failed attempt worth keeping: continue from it rather than starting over
            mission["base_worktree"] = builds_on = attempt_wt
        gate = autopilot.entry_gate(order, mission["project_path"], orch.head,
                                    cwd=mission.get("base_worktree") or mission["project_path"])
        nxt = {"index": len(mission["steps"]) + 1, "order": gate["order"].model_dump(),
               "entry_notes": gate["notes"], "plan_summary": plan.get("summary", ""), "run_id": None, "result": None,
               "builds_on_failed_attempt": builds_on}
        mission["steps"].append(nxt)
        if gate["escalate"]:
            nxt["run_id"] = self._record_escalation(orch, mission, gate["order"], gate["escalate"])
            nxt["result"] = self._evidence(orch, nxt["run_id"])
            return self._finish(mission, "BLOCKED", summary=plan.get("summary", ""), blocked=gate["escalate"])
        self.store.save(mission)
        self.notify(f"[미션 {nxt['index']}/{total}] HEAD 계획: {plan.get('summary', '')[:400]}\n다음 단계: {order.goal[:300]}",
                    role="HEAD")
        return mission

    def _execute(self, orch, mission: Dict[str, Any], step: Dict[str, Any]) -> None:
        order = OrderSchema(**step["order"])
        project = mission["project_path"]
        rid = step.get("run_id")
        row = orch.sm.get_run(rid) if rid else None
        if row and row["current_state"] in TERMINAL_STATES:
            return
        if row and row["current_state"] != State.IDLE:
            orch.resume(rid)                              # interrupted mid-pipeline (e.g. reboot)
            return
        if not rid:
            rid = orch.reserve_run_id(project, order.goal)
            step["run_id"] = rid
            orch._save_json(rid, "mission_base.json", {"mission_id": mission["mission_id"],
                                                        "base_worktree": mission.get("base_worktree")})
            self.store.save(mission)
        else:
            orch._reserved_run_ids = set(getattr(orch, "_reserved_run_ids", set())) | {rid}
        self.notify(f"[미션 {step['index']}/{mission['max_steps']}] 실행 시작: {order.goal[:300]}", run_id=rid)
        try:
            files = (orch._read_project_context(mission.get("base_worktree") or project) or {}).get("files") or []
        except Exception:
            files = []
        orch.mission_context = {
            "goal": mission["goal"], "step": step["index"], "max_steps": mission["max_steps"], "files": files,
            "history": [{"step": s["index"], "goal": (s["order"].get("goal") or "")[:400],
                         "result": (s.get("result") or {}).get("final_state"),
                         "note": self._one_line(s["result"]) if s.get("result") else None}
                        for s in mission["steps"] if s["index"] < step["index"]]}
        try:
            orch.run(project, order.goal, run_id=rid, order=order, base_worktree=mission.get("base_worktree"))
        except Exception as exc:
            row = orch.sm.get_run(rid) or {}
            if row.get("current_state") not in TERMINAL_STATES:
                from core.process_runner import OperationStopped
                label = "" if isinstance(exc, OperationStopped) else "MISSION_STEP_EXCEPTION: "
                orch.sm.transition_to(rid, State.FAIL, details=f"{label}{str(exc)[:500]}")

    @staticmethod
    def _record_escalation(orch, mission, order: OrderSchema, reason: str) -> str:
        rid = orch._create_run_with_retry(None, mission["project_path"], order.goal)
        orch._save_json(rid, "order.json", order)
        # if the user approves, the resumed run must still build on the previous milestone
        orch._save_json(rid, "mission_base.json", {"mission_id": mission["mission_id"],
                                                    "base_worktree": mission.get("base_worktree")})
        orch.sm.log_audit(rid, "HEAD", "MISSION_ESCALATION", reason)
        orch.sm.transition_to(rid, State.HUMAN_REQUIRED, details=reason)
        return rid

    # ------------------------------------------------------------------ HEAD planning
    @staticmethod
    def _budget_stop(mission: Dict[str, Any]) -> Optional[str]:
        from core import usage
        error = usage.current_block(mission.get("mission_id"))
        if error:
            return error
        cap = int(mission.get("max_ai_calls") or 0)
        if not cap:
            return None
        try:
            calls = usage.mission_totals(mission["mission_id"])["calls"]
        except (OSError, ValueError, sqlite3.Error):
            return "AI call budget unavailable: check the usage ledger before resuming."
        if calls >= cap:
            return (f"AI call budget used: {calls} calls (limit {cap}, autonomy.max_ai_calls). "
                    "The work so far is kept.")
        return None

    def _inline_plan(self, orch, mission: Dict[str, Any], step: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The next move HEAD already gave together with its PASS verdict, when that verdict is what the run ended
        on. Anything else (the gate overrode the verdict, the answer had no usable plan, the ORDER contradicts
        itself) returns None and the ordinary planning call runs."""
        result = step.get("result") or {}
        if result.get("final_state") != State.PASS or not step.get("run_id"):
            return None
        saved = orch._load_json(step["run_id"], "next_plan.json") or {}
        plan = saved.get("plan")
        if saved.get("decision") != "PASS" or not isinstance(plan, dict):
            return None
        status = str(plan.get("status", "")).upper()
        if status == "CONTINUE":
            try:
                if autopilot.order_conflicts(OrderSchema(**(plan.get("order") or {}))):
                    return None
            except Exception:
                return None
        elif status != "DONE":
            return None                       # BLOCKED and anything unexpected get the dedicated planning call
        orch.sm.log_audit(step["run_id"], "ORCHESTRATOR", "MISSION_PLAN_INLINE",
                          f"next move taken from the PASS verdict ({status}); no separate planning call")
        return plan

    def _plan(self, orch, mission: Dict[str, Any]) -> Dict[str, Any]:
        history = [{"step": s["index"], "goal": s["order"].get("goal"),
                    "acceptance_criteria": s["order"].get("acceptance_criteria"),
                    "result": s.get("result")} for s in mission["steps"]]
        where = mission.get("base_worktree") or mission["project_path"]
        try:
            context = orch._read_project_context(where)
        except Exception:
            context = {"project_path": where}
        from core import project_history
        project_history.attach(context, mission["project_path"], getattr(orch, "config", None))
        last_run = mission["steps"][-1].get("run_id") or mission["mission_id"]
        from core import usage
        usage.set_context(stage="MISSION_PLANNING", run_id=None)
        tried, err = set(), None
        for attempt in range(4):
            tried.add(orch._get_agent_domain(orch.head))
            try:
                plan = orch.head.plan_next(mission["goal"], history, context, cwd=where) or {}
                status = str(plan.get("status", "")).upper()
                if status == "CONTINUE":
                    problems = autopilot.order_conflicts(OrderSchema(**(plan.get("order") or {})))
                    if not problems:
                        return plan
                    # HEAD's own ORDER contradicts itself (e.g. "create data/x.json" while protecting data/*.json):
                    # it would fail in the Builder every time, so HEAD gets it back with the exact conflict.
                    err = "ORDER_CONFLICT: " + "; ".join(problems)[:600]
                    context["previous_plan_rejected"] = (
                        err + ". Fix the ORDER: every required output must be inside allowed_paths and must not match "
                        "protected_paths. To protect existing files next to a new one, list them by exact name instead "
                        "of a wildcard that also covers the new file.")
                    orch.sm.log_audit(last_run, "ORCHESTRATOR", "MISSION_PLAN_RETRY", f"attempt {attempt + 1}: {err}")
                    continue
                if status in ("DONE", "BLOCKED"):
                    return plan
                err = f"invalid plan status {status!r}"
            except Exception as exc:
                err = str(exc)[:300]
            orch.sm.log_audit(last_run, "ORCHESTRATOR", "MISSION_PLAN_RETRY", f"attempt {attempt + 1}: {err}")
            if attempt >= 1 and not orch._swap_agent("head", last_run, _NullLogger(), tried, "MISSION_PLANNING", err):
                break
        return {"status": "STALLED", "reason": err, "summary": ""}

    # ------------------------------------------------------------------ evidence / reporting
    @staticmethod
    def _evidence(orch, run_id: str) -> Dict[str, Any]:
        row = orch.sm.get_run(run_id) or {}
        trans = orch.sm.get_transitions(run_id)
        ver = orch._load_json(run_id, "verification.json") or {}
        rev = orch._load_json(run_id, "review.json") or {}
        dec = orch._load_json(run_id, "decision.json") or {}
        bld = orch._load_json(run_id, "builder.json") or {}
        return {
            "run_id": run_id, "final_state": row.get("current_state"), "worktree_path": row.get("worktree_path"),
            "stop_detail": ((trans[-1].get("details") if trans else "") or "")[:1500],
            "tests": ver.get("test_counts"), "verification": (ver.get("summary") or "")[:600],
            "verify_command": (ver.get("test") or {}).get("command"), "verify_exit": (ver.get("test") or {}).get("exit_code"),
            "verification_status": ver.get("status"),
            "review_verdict": rev.get("verdict"),
            "review_findings": (list(rev.get("p0") or []) + list(rev.get("p1") or []) + list(rev.get("p2") or []))[:10],
            "head_rationale": (dec.get("rationale") or "")[:1200],
            "files_changed": bld.get("files_modified"),
            "repair_rounds": len(orch._load_json(run_id, "repair_history.json") or []),
        }

    @staticmethod
    def _usage_limit_stop(result: Dict[str, Any], orch=None, prior_provider=None) -> Optional[str]:
        """Only this run's explicit CLI failure can establish a new quota pause."""
        if not result or result.get("final_state") == State.PASS:
            return None
        detail = result.get("stop_detail") or ""
        if any(marker in detail for marker in autopilot.USER_STOP_MARKERS
               if marker not in ("PROVIDER_FAILURE", "No usable provider")):
            return None                                      # never override a money/security/user-decision gate
        run_id = result.get("run_id")
        if not run_id:
            return None
        from core import usage
        try:
            rows = usage._rows("run_id=? AND source='live'", (run_id,))
        except (OSError, ValueError, sqlite3.Error):
            return None
        if rows:
            last = rows[-1]
            return last["provider"] if last["error_category"] == "QUOTA" else None
        if prior_provider and (detail.startswith("PROVIDER_FAILURE") or detail.startswith("No usable provider")):
            # A repeated manual resume may be gated before a CLI is called.
            # Do not turn an already-known quota pause into a cached dead end.
            from core.provider_manager import ProviderStatus
            state = getattr(getattr(orch, "pm", None), "status_map", {}).get(prior_provider)
            if state in (ProviderStatus.QUOTA_EXHAUSTED, ProviderStatus.RECOVERING):
                return prior_provider
        return None

    @staticmethod
    def _one_line(result: Dict[str, Any]) -> str:
        tests = result.get("tests") or {}
        parts = []
        if tests:
            parts.append(f"테스트 {tests.get('passed', 0)} 통과/{tests.get('failed', 0)} 실패")
        if result.get("review_verdict"):
            parts.append(f"리뷰 {result['review_verdict']}")
        if result.get("repair_rounds"):
            parts.append(f"자동 수정 {result['repair_rounds']}회")
        if result["final_state"] != State.PASS:
            parts.append((result.get("stop_detail") or "")[:200])
        return ", ".join(parts)

    def _finish(self, mission: Dict[str, Any], status: str, summary: str = "", blocked: Optional[str] = None,
                *, allow_apply: bool = True):
        if self._stop_reason(mission["mission_id"]):           # a stopped mission is neither completed nor applied
            return self.store.load(mission["mission_id"])
        passed = sum(1 for s in mission["steps"] if (s.get("result") or {}).get("final_state") == State.PASS)
        if status == "DONE" and passed == 0:
            # HEAD may judge the goal met, but nothing passed review and verification: nothing is delivered.
            status = "INCOMPLETE"
            blocked = "HEAD declared the goal met, but no milestone passed review and verification"
        mission["status"] = status
        mission["summary"] = summary or mission.get("summary", "")
        mission["blocked_reason"] = blocked
        self.store.save(mission)
        if mission["status"] == "STOPPED":
            return mission
        where = mission.get("base_worktree") or "(아직 통과한 단계 없음)"
        head_line = {"DONE": "미션 완료", "BLOCKED": "미션 보류 - 사용자 결정 필요",
                     "INCOMPLETE": "미션 중단 - 단계 예산 소진 또는 계획 불가", "FAILED": "미션 실패"}[status]
        quota_pause = (status == "BLOCKED" and str(blocked or "").startswith("USAGE_LIMIT:")
                       and bool(mission["steps"][-1].get("limit_paused")))
        if quota_pause:
            head_line = "미션 일시정지 - AI 사용 한도"
        text = (f"{head_line} ({passed}/{len(mission['steps'])} 단계 통과)\n"
                f"목표: {mission['goal'][:300]}\n{mission['summary'][:1500]}\n결과물 위치(작업본): {where}")
        if blocked:
            text += f"\n사유: {blocked[:600]}"
        if status != "DONE" and any(_not_verified(s.get("result")) for s in mission["steps"]):
            text += "\n" + NO_VERIFICATION_HINT
        # Measured before applying: afterwards the project and the result are the same and nothing differs.
        size_line = self._change_size_line(mission)
        # Apply first, so the one final message says whether the project now holds the result.
        applied_line = None if quota_pause or not allow_apply else self._auto_apply(mission)
        if size_line:
            text += "\n" + size_line
        if applied_line:
            text += "\n" + applied_line
        from core import usage
        try:
            spent = usage.mission_totals(mission["mission_id"])
        except (OSError, ValueError, sqlite3.Error):
            spent = None
            text += "\n사용량 집계를 확인할 수 없습니다."
        if spent and spent["calls"]:
            cap = int(mission.get("max_ai_calls") or 0)
            text += (f"\n사용량: AI 호출 {spent['calls']}회" + (f" (한도 {cap}회)" if cap else "")
                     + f", 약 {spent['tokens']:,} 토큰")
        self.notify(text, run_id=mission["steps"][-1].get("run_id"), role="HEAD")
        return mission

    def _change_size_line(self, mission: Dict[str, Any]) -> Optional[str]:
        """The size of everything the mission changes in the project, for the final message. Each step is held to
        the safety caps, but a mission of several steps can add up to far more than one step may change; the total
        is reported (never blocked) so the operator sees it before trusting the result."""
        rid = deliverable_run_id(mission)
        if not rid:
            return None
        try:
            from core.result_manager import ResultManager
            config = getattr(self.factory(), "config", {}) or {}
            totals = ResultManager(config=config).change_totals(rid)
        except Exception:
            return None
        if not totals:
            return None
        mission["change_totals"] = totals
        self.store.save(mission)
        line = (f"미션 전체 변경: {totals['files']}개 파일 (새 파일 {totals['new_files']}개), "
                f"+{totals['added']}줄 / -{totals['removed']}줄")
        caps = config.get("safety") or {}
        try:
            cap_files, cap_lines = int(caps.get("max_files_changed")), int(caps.get("max_diff_lines"))
        except (TypeError, ValueError):
            return line
        if totals["files"] > cap_files or totals["added"] + totals["removed"] > cap_lines:
            line += f". 한 단계 상한({cap_files}개 파일, {cap_lines}줄)을 넘는 누적 변경이니 내용을 직접 확인하세요."
        return line

    def _auto_apply(self, mission: Dict[str, Any]) -> Optional[str]:
        """Deliver the finished work into the project when the mission's policy says so, and return the line that
        reports it. Only PASSED milestones are ever applied; a conflict with the user's own edits blocks instead of
        overwriting."""
        policy = mission.get("auto_apply") or "off"
        rid = deliverable_run_id(mission)
        if not rid or policy not in ("on_done", "on_pass") or mission.get("status") not in END_STATES:
            return None
        if policy == "on_done" and mission["status"] != "DONE":
            return None
        current = self.store.load(mission["mission_id"])
        if not current or current.get("status") != mission["status"] or current.get("auto_apply") != policy:
            return None
        try:
            from core.result_manager import ResultManager
            orch = self.factory()
            result = ResultManager(config=getattr(orch, "config", {}) or {}).apply_tree(
                rid, request_id="auto-" + mission["mission_id"], applied_by="DIRECTOR_AUTO", on_conflict="block")
        except Exception as exc:
            result = {"status": "error", "error": str(exc)[:500]}
        mission["applied"] = {"run_id": rid, "at": _now(), **{k: v for k, v in result.items() if k != "request_id"}}
        self.store.save(mission)
        if result.get("status") == "applied":
            return (f"결과물을 프로젝트에 적용했습니다: {len(result.get('files', []))}개 파일 "
                    f"({mission['project_path']}). 적용 후 테스트: {result.get('verification')}")
        if result.get("status") == "nothing_to_apply":
            return "적용할 변경이 없습니다: 프로젝트가 이미 이 결과와 같습니다."
        why = "; ".join(result.get("blocks") or []) or result.get("reason") or result.get("error") or result.get("status")
        return (f"결과물을 자동 적용하지 않았습니다 ({result.get('status')}): {str(why)[:400]}. "
                f"작업본: {mission.get('base_worktree')}")


class _NullLogger:
    def __getattr__(self, name):
        return lambda *a, **k: None


def finalize_stopped_runs(mission: Dict[str, Any], sm) -> List[str]:
    """Close unfinished runs of a STOPPED mission after its worker exits.

    Completed results and worktrees are preserved. Callers repairing historical
    records must first verify that the owning worker is no longer running.
    """
    if mission.get("status") != "STOPPED":
        return []
    closed = []
    for step in mission.get("steps", []):
        rid = step.get("run_id")
        row = sm.get_run(rid) if rid else None
        if row and row["current_state"] not in TERMINAL_STATES:
            sm.transition_to(rid, State.FAIL, details="MISSION_STOPPED: " + (mission.get("blocked_reason") or "operator stopped mission"))
            closed.append(rid)
    return closed


def finalize_orphaned_runs(store: Optional[MissionStore] = None, sm=None) -> List[str]:
    """Server start: a mission that is no longer RUNNING but still names an owner process that is gone (the app or
    server was quit while it worked) never ran its own cleanup, so its last run stayed BUILDING/VERIFYING forever.
    Close those runs as the worker would have, and release the owner."""
    from core.state_machine import StateMachine
    store = store or MissionStore()
    sm = sm or StateMachine()
    closed: List[str] = []
    for m in store.all():
        owner = m.get("owner_pid")
        if m.get("status") == "RUNNING" or not owner or _pid_alive(owner):
            continue
        for step in m.get("steps", []):
            rid = step.get("run_id")
            row = sm.get_run(rid) if rid else None
            if row and row["current_state"] not in TERMINAL_STATES:
                reason = m.get("blocked_reason") or f"mission {m.get('status')}"
                sm.transition_to(rid, State.FAIL, details=f"ORPHANED_RUN_CLOSED: worker process {owner} is gone ({reason})")
                closed.append(rid)
        m["owner_pid"] = None
        store.save(m, force=True)
    return closed


def stop_request(mission_id: str, reason: str = "", by: str = "사용자", store: Optional[MissionStore] = None) -> Optional[Dict[str, Any]]:
    """Mark a RUNNING mission STOPPED. The mission loop exits after the current step (or at once if the step's CLI
    is killed by the caller); resume-on-start never picks a STOPPED mission up; reopen() continues it later."""
    store = store or MissionStore()
    with store.lock():
        m = store.load(mission_id)
        if not m or m.get("status") != "RUNNING":
            return m
        m["status"] = "STOPPED"
        m["stopped_at"] = _now()
        m["blocked_reason"] = f"{by} 지시로 정지" + (f": {reason[:300]}" if reason else "") + " · 이어가려면 '재개'"
        store._save_locked(m, force=True)
        return m


def missions_to_resume(store: Optional[MissionStore] = None) -> List[Dict[str, Any]]:
    """RUNNING missions whose owning process is gone (restart / crash)."""
    store = store or MissionStore()
    return [m for m in store.all() if m.get("status") == "RUNNING"
            and (not m.get("owner_pid") or (m["owner_pid"] != os.getpid() and not _pid_alive(m["owner_pid"])))]
