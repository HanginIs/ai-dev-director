"""Offline regression cases for the HanginIs mission controls."""
from types import SimpleNamespace
from unittest.mock import Mock
import sqlite3

import pytest
from click.testing import CliRunner

from core import usage
from core.mission import MissionRunner, MissionStore, stop_request
from core.process_runner import ProcessTreeRunner
from core.result_manager import ResultManager, _sha, _file_state
from schemas.order import OrderSchema


def ready(tmp_path, policy=None):
    orch = SimpleNamespace(config={}, sm=Mock(), _load_json=Mock(return_value={
        "decision": "PASS", "plan": {"status": "DONE", "summary": "ready"}}))
    orch.sm.get_run.return_value = {"current_state": "PASS"}
    runner = MissionRunner(lambda: orch, MissionStore(tmp_path / "missions"), notify=Mock())
    m = runner.create(str(tmp_path), "demo", OrderSchema(goal="demo", allowed_paths=["a.py"]),
                      config={}, auto_apply=policy)
    m["steps"][0].update(run_id="RUN-SAMPLE", result={"final_state": "PASS", "verification_status": "PASS",
                                                      "worktree_path": str(tmp_path / "work")})
    runner.store.save(m)
    runner._change_size_line = Mock(return_value=None)
    return runner, m


@pytest.mark.parametrize("policy", [None, "of", "false", "off", True])
def test_fail_closed_policy(tmp_path, monkeypatch, policy):
    runner, m = ready(tmp_path, policy)
    apply = Mock(return_value={"status": "blocked"})
    monkeypatch.setattr(ResultManager, "apply_tree", apply)
    runner._finish(m, "DONE")
    apply.assert_not_called()
    assert m["auto_apply"] == "off"


def test_stop_at_final_save_wins(tmp_path, monkeypatch):
    runner, m = ready(tmp_path, "on_pass")
    original = runner.store.save
    apply = Mock(return_value={"status": "blocked"})
    monkeypatch.setattr(ResultManager, "apply_tree", apply)

    def interrupt(value, *args, **kwargs):
        if value["status"] == "DONE":
            stop_request(m["mission_id"], store=runner.store)
        return original(value, *args, **kwargs)

    monkeypatch.setattr(runner.store, "save", interrupt)
    assert runner._finish(m, "DONE")["status"] == "STOPPED"
    apply.assert_not_called()
    runner.notify.assert_not_called()


def test_manual_apply_does_not_claim_verification(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    src, dst = tmp_path / "candidate.py", proj / "a.py"
    src.write_text("a=2")
    dst.write_text("a=1")
    rm = ResultManager(sm=Mock(), config={})
    rm._set_state = Mock()
    pre = dict(project_path=str(proj), base_commit="fixture", manifest=[
        dict(path="a.py", source=str(src), sha256=_sha(src), target_before=_file_state(dst))])
    result = rm._apply_locked("RUN-UNTESTED", pre, "request", "HUMAN", None)
    assert result["status"] == "applied" and result["verification_status"] == "NOT_RUN"
    assert "verified" not in rm._set_state.call_args.args[2]
    assert dst.read_text() == "a=2"


def test_last_answer_needs_no_additional_call(tmp_path, monkeypatch):
    runner, m = ready(tmp_path, "on_pass")
    m["max_ai_calls"] = 1
    monkeypatch.setattr(usage, "mission_totals", lambda mid: dict(calls=1, tokens=5))
    runner._plan = Mock(side_effect=AssertionError("no extra call"))
    runner._auto_apply = Mock()
    assert runner._advance(m)["status"] == "DONE"
    runner._auto_apply.assert_not_called()


def test_ledger_write_error_blocks_call(monkeypatch):
    launch = Mock()
    monkeypatch.setattr(ProcessTreeRunner, "_run_process", launch)
    monkeypatch.setattr(ProcessTreeRunner, "_guarded", lambda argv: False)
    monkeypatch.setattr(usage, "call_started", Mock(side_effect=sqlite3.OperationalError("busy")))
    token = usage.begin_mission("MSN-METERED", 1)
    try:
        with pytest.raises(usage.LedgerBlocked, match="ledger"):
            ProcessTreeRunner.run(["codex"], stdin_data="demo")
    finally:
        usage.end_mission(token)
    launch.assert_not_called()


def test_replay_has_last_call():
    with usage._conn() as db:
        db.executemany("INSERT INTO ai_usage(started_at,provider,mission_id,status,run_id) VALUES "
                       "('same','OPENAI','replay','OK',?)", [(str(n),) for n in range(401)])
    assert [x["run_id"] for x in usage.mission_calls("replay")] == [str(n) for n in range(401)]
    assert len(usage.mission_calls("replay", limit=2)) == 2


def test_atomic_call_reservation():
    token = usage.begin_mission("cap", 1)
    try:
        assert usage.call_started(["codex"], "first")
        with pytest.raises(usage.LedgerBlocked):
            usage.call_started(["claude"], "second")
        assert usage.mission_totals("cap")["calls"] == 1
    finally:
        usage.end_mission(token)
    assert not usage.current_block("cap")
