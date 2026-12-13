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
