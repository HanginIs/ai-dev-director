"""v3.2.2 (2026-11-29) - polish cap. Measured on a real mission with a Codex HEAD: tests green and the review passed
without P0/P1, yet HEAD sent milestones back five times, each a full build + review + verdict. Above that line HEAD
gets autonomy.max_polish_rounds rounds (default 1); below it nothing changes."""
import logging

import pytest

from schemas.decision import DecisionSchema
from schemas.order import OrderSchema
from schemas.review_result import ReviewResultSchema
from tests.test_v306_head_proxy_autonomy import proxy_orch

pytestmark = pytest.mark.head_proxy
LOG = logging.getLogger("test")


class Reached(Exception):
    pass


def finalize(monkeypatch, history, decision="FAIL", passed=True, p1=(), verdict="pass", rationale="rename two helpers",
             verification_status="PASS", **autonomy):
    """Returns ('repair', audits) when a correction round started, ('gate', decision, audits) when the run went on
    to the final gate."""
    orch = proxy_orch(max_repairs=3, **autonomy)
    audits = []
    monkeypatch.setattr(orch, "_load_json", lambda run_id, name: list(history) if name == "repair_history.json" else None)
    monkeypatch.setattr(orch, "_save_json", lambda *a, **k: None)
    monkeypatch.setattr(orch.sm, "transition_to", lambda *a, **k: None)
    monkeypatch.setattr(orch.sm, "log_audit", lambda run_id, agent, action, payload=None: audits.append(action))
    monkeypatch.setattr(orch, "run_builder_stage", lambda *a, **k: (None, {"repair": True}))

    def gate(d, review, logger):
        raise Reached(d)
    monkeypatch.setattr(orch, "apply_final_pass_gate", gate)
    order = OrderSchema(goal="g", allowed_paths=["src/"], required_outputs=["src/a.py"], acceptance_criteria=["works"])
    d = DecisionSchema(decision=decision, rationale=rationale, next_steps=["tidy names"])
    review = ReviewResultSchema(verdict=verdict, p0=[], p1=list(p1), p2=["naming"], summary="ok")
    try:
        out = orch._finalize("RUN-X", d, review, LOG, [], order=order, builder_result=None,
                             verification={"passed": passed, "status": verification_status, "summary": "Test: PASS"}, worktree_path=".")
    except Reached as reached:
        return "gate", reached.args[0], audits
    assert out == {"repair": True}
    return "repair", None, audits


POLISHED = [{"round": 1, "polish": True}]


def test_first_polish_request_is_honoured(monkeypatch):
    kind, _, audits = finalize(monkeypatch, [])
    assert kind == "repair" and "POLISH_CAP_REACHED" not in audits


def test_second_polish_request_passes_the_milestone_and_keeps_the_request(monkeypatch):
    kind, decision, audits = finalize(monkeypatch, POLISHED)
    assert kind == "gate" and decision.decision == "PASS" and "POLISH_CAP_REACHED" in audits
    assert "rename two helpers" in decision.rationale and decision.next_steps == ["tidy names"]


def test_real_repairs_do_not_use_up_the_polish_round(monkeypatch):
    kind, _, _ = finalize(monkeypatch, [{"round": 1, "polish": False}, {"round": 2}])
    assert kind == "repair"


@pytest.mark.parametrize("kw", [{"passed": False}, {"verification_status": "NOT_RUN"}, {"verification_status": "FAIL"}, {"p1": ["breaks import"]}, {"verdict": "changes_required"}])
def test_below_the_line_nothing_changes(monkeypatch, kw):
    kind, _, audits = finalize(monkeypatch, POLISHED, **kw)
    assert kind == "repair" and "POLISH_CAP_REACHED" not in audits


def test_a_serious_reason_is_never_waved_through(monkeypatch):
    kind, _, audits = finalize(monkeypatch, POLISHED, rationale="the code places a live account order with real money")
    assert kind == "repair" and "POLISH_CAP_REACHED" not in audits


def test_limit_is_a_setting(monkeypatch):
    assert finalize(monkeypatch, [], max_polish_rounds=0)[0] == "gate"
    assert finalize(monkeypatch, POLISHED, max_polish_rounds=2)[0] == "repair"
    assert finalize(monkeypatch, POLISHED * 2, max_polish_rounds=-1)[0] == "repair"      # -1 = no cap; max_repairs still applies
