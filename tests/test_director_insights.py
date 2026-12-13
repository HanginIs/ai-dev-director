import json

import dashboard_server as dashboard
from core import mission_insights as insights
from core.state_machine import State
from tests.test_v301_companion_http import http_server, request
from tests.test_v312_delivery import project, fake_run, reviewed, snapshot, cleanup_runs, RUNS


def test_inspection_is_private_and_uses_selected_session(http_server, tmp_path, monkeypatch):
    proj = project(tmp_path)
    config = {role: {"provider": "codex"} for role in ("head", "builder", "reviewer")}
    config.update(autonomy={"profiles": {"quick": {"max_ai_calls": 8, "max_steps": 3}}},
                  projects={str(proj): {"verification": {"test_command": ["pytest", "--secret=hidden"]}}})
    monkeypatch.setattr(dashboard, "load_config", lambda: config)
    monkeypatch.setattr(dashboard, "active_session_id", lambda: "local")
    monkeypatch.setattr(dashboard.ChatManager, "get_session", lambda self, sid: {"project_path": str(proj)})
    url = "/ops/insights?tag=%5Bquick%5D&project=/"
    assert request(http_server, "GET", url)[0] == 403
    headers = {"Cookie": "director_session=test-token"}
    assert request(http_server, "GET", url + "&mission_id=../", headers=headers)[0] == 400
    code, payload = request(http_server, "GET", url, headers=headers)
    assert code == 200 and b"hidden" not in payload
    data = json.loads(payload)
    assert data["project"] == "proj" and data["changes"] == 1 and data["checks"]["테스트"] == "pytest"
    assert data["steps"] == 3 and data["cap"] == 8 and data["auto_apply"] == "off"


def sample(proj, rid, wt):
    return dict(mission_id="MSN-TST", project_path=str(proj), status="DONE",
                steps=[dict(index=1, run_id=rid, result=dict(final_state=State.PASS, worktree_path=str(wt)))])


def test_preview_is_read_only_and_excludes_conflicts(tmp_path, cleanup_runs):
    proj = project(tmp_path)
    rid = "RUN-PREVIEW"
    cleanup_runs.append(rid)
    wt = fake_run(proj, rid, snapshot(str(proj)))
    (wt / "a.py").write_text("a = 2\n")
    (proj / "a.py").write_text("a = 3\n")
    (wt / "new.py").write_text("x = 1\ny = 2\n")
    reviewed(rid)
    info = insights.review(sample(proj, rid, wt), {})
    assert info["files"] == [dict(path="new.py", kind="A", added=2, removed=0)]
    assert info["conflicts"] == ["a.py"] and not info["test_executed"]
    assert not (proj / "new.py").exists() and (proj / "a.py").read_text() == "a = 3\n"
    (wt / "new.py").write_text("changed after review")
    assert insights.review(sample(proj, rid, wt), {})["blocks"]


def test_recovery_distinguishes_quota_budget_and_repeat(tmp_path):
    from tests.test_v309_trinity_stage import record
    from core import usage
    m = sample(tmp_path, "RUN-OK", tmp_path)
    m.update(status="BLOCKED", max_steps=7, max_ai_calls=2, mission_id="MSN-RETRY")
    step = dict(index=2, result=dict(final_state="FAIL", worktree_path="/old/try2", verify_exit=5,
                                     verify_command="pytest"), limit_paused=True, limit_retry_worktrees=["/old/try1"])
    m["steps"].append(step)
    token = usage.begin_mission(m["mission_id"], 2)
    try:
        record("HEAD", "codex", m["mission_id"], "RUN-2", "PLANNING", exit_code=1)
        q = insights.recovery(m)
        assert q["cause"] == "quota" and q["pending"] == ["try1", "try2"] and q["passed"] == 1
        assert q["resume_steps"] == 7 and q["providers"]["OPENAI"]["failed"] == 1
        record("HEAD", "codex", m["mission_id"], "RUN-2", "PLANNING")
        b = insights.recovery(m)
        assert b["cause"] == "budget" and b["started"] == 2 and not b["resume_steps"]
        m.update(max_ai_calls=0, status="FAILED")
        m["steps"].append(dict(step, limit_paused=False))
        assert insights.recovery(m)["cause"] == "repeat"
    finally:
        usage.end_mission(token)


def test_grant_is_explicit_once_and_manual(tmp_path, monkeypatch):
    import pytest
    from tests.test_hanginis_controls import ready
    runner, m = ready(tmp_path, "on_pass")
    mid = m["mission_id"]
    m.update(status="INCOMPLETE", max_ai_calls=2)
    runner.store.save(m)
    monkeypatch.setattr(insights.usage, "mission_totals", lambda _: {"calls": 2})
    with pytest.raises(ValueError):
        runner.grant_calls(mid, tmp_path / "other", 1)
    assert runner.grant_calls(mid, tmp_path, 1) == 3
    with pytest.raises(ValueError):
        runner.grant_calls(mid, tmp_path, 1)
    updated = runner.store.load(mid)
    assert updated["auto_apply"] == "off" and updated["call_grants"][0]["before"] == 2


def test_delivery_limits_recheck_human_and_automatic_paths(tmp_path, cleanup_runs):
    from core.result_manager import ResultManager
    proj = project(tmp_path)
    rid = "RUN-RULES"
    cleanup_runs.append(rid)
    wt = fake_run(proj, rid, snapshot(str(proj)))
    (wt / "a.py").write_text("a = 2\n")
    (wt / "new.py").write_text("x = 1\n")
    reviewed(rid)
    rules = dict(max_lines=2, max_files=1, manual_only=True, protected_paths=["A.py"], require_tests=True)
    config = {"projects": {str(proj): {"delivery": rules}}}
    rm = ResultManager(config=config)
    info = insights.review(sample(proj, rid, wt), config)
    assert len(info["blocks"]) == 4
    assert len(rm.apply_tree(rid, applied_by="DIRECTOR_AUTO")["blocks"]) == 5
    assert rm.apply_tree(rid, applied_by="HUMAN")["status"] == "blocked"
    assert (proj / "a.py").read_text() == "a = 1\n" and not (proj / "new.py").exists()
    rules.clear()
    rules.update(max_lines=3, max_files=2, manual_only=True)
    assert rm.tree_preconditions(rid, allow_not_run=True)["ok"]
    assert not rm.tree_preconditions(rid)["ok"]
    rules.update(max_lines="3")
    assert not rm.tree_preconditions(rid, allow_not_run=True)["ok"]


def test_required_tests_missing_after_copy_restore_original(tmp_path, cleanup_runs):
    from core.result_manager import ResultManager
    proj = project(tmp_path)
    rid = "RUN-RESTORE"
    cleanup_runs.append(rid)
    wt = fake_run(proj, rid, snapshot(str(proj)))
    (wt / "a.py").write_text("a = 2\n")
    reviewed(rid)
    (RUNS / rid / "verification.json").write_text(json.dumps({"test": {"executed": True, "passed": True}}))
    cfg = {"projects": {str(proj): {"delivery": {"require_tests": True},
                                   "verification": {"test_command": None}}}}
    result = ResultManager(config=cfg).apply_tree(rid)
    assert result["status"] == "rolled_back"
    assert (proj / "a.py").read_text() == "a = 1\n"


def test_rules_are_scoped_and_strict_for_unmeasurable_files(tmp_path):
    from core.delivery_rules import rules_for, violations
    from core.result_manager import ResultManager
    src = tmp_path / "binary"
    src.write_bytes(b"abc\0")
    rules = {"max_lines": 5}
    config = {"projects": {str(tmp_path): {"delivery": rules}}}
    assert rules_for(config, tmp_path / "other") == {}
    assert rules_for(config, tmp_path) == rules
    assert violations(rules, tmp_path, [{"path": "x", "source": str(src)}], {}, True, ResultManager._line_delta)
