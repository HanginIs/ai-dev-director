"""Switching Antigravity off is a choice, not an outage.

2026-11-29: every status refresh while the switch was off recorded a failure (18 of them). Switched back on,
Antigravity sat in RECOVERING with a 10-minute trial cooldown, so TRIAD research said only 2 of 3 AIs were usable,
although no real Antigravity call had failed."""
import pytest

from core import env_utils
from core import provider_manager as pmod
from core.provider_manager import ProviderManager, ProviderStatus


@pytest.fixture
def probe(monkeypatch):
    state = {"on": True, "version": "1.5.19"}
    monkeypatch.setattr(env_utils, "antigravity_enabled", lambda: state["on"])
    monkeypatch.setattr(pmod, "resolve_cli", lambda name: "/bin/" + name)
    monkeypatch.setattr(ProviderManager, "_get_cli_version", lambda self, cli, arg="--version": state["version"])
    return state


def row(pm, domain="GOOGLE"):
    return pm._health_row(domain)


def google_metrics(pm):
    with pm._get_conn() as conn:
        return conn.execute("SELECT COUNT(*) FROM provider_metrics WHERE provider='GOOGLE'").fetchone()[0]


def test_refreshes_while_off_record_no_failures_and_switching_on_restores_healthy(probe):
    pm = ProviderManager()
    pm.set_status("GOOGLE", ProviderStatus.HEALTHY)
    metrics = google_metrics(pm)
    probe["on"] = False
    for _ in range(3):
        pm.check_health(force=True)
    r = row(pm)
    assert r["status"] == "UNAVAILABLE" and r["failure_reason"].startswith("switched off (was HEALTHY")
    assert r["consecutive_failures"] == 0 and r["next_trial_at"] is None
    assert google_metrics(pm) == metrics
    assert "GOOGLE" not in pm.usable_domains()
    probe["on"] = True
    pm.check_health(force=True)
    assert pm.get_status("GOOGLE") == ProviderStatus.HEALTHY and row(pm)["failure_reason"] is None
    assert "GOOGLE" in ProviderManager().usable_domains()


def test_an_earlier_outage_is_kept_through_the_switch(probe):
    pm = ProviderManager()
    pm.set_status("GOOGLE", ProviderStatus.QUOTA_EXHAUSTED, "quota")
    probe["on"] = False
    pm.check_health()
    probe["on"] = True
    pm.check_health(force=True)
    assert pm.get_status("GOOGLE") == ProviderStatus.QUOTA_EXHAUSTED


def test_switching_on_with_a_dead_cli_is_not_restored(probe):
    pm = ProviderManager()
    pm.set_status("GOOGLE", ProviderStatus.HEALTHY)
    probe["on"] = False
    pm.check_health()
    probe["on"], probe["version"] = True, None
    pm.check_health(force=True)
    assert pm.get_status("GOOGLE") == ProviderStatus.TIMEOUT


def test_old_switch_records_without_the_earlier_status_keep_the_cautious_path(probe):
    pm = ProviderManager()
    pm.set_status("GOOGLE", ProviderStatus.UNAVAILABLE,
                  "switched off (console Antigravity switch or antigravity.enabled: false)")
    pm.check_health(force=True)
    assert pm.get_status("GOOGLE") == ProviderStatus.RECOVERING
