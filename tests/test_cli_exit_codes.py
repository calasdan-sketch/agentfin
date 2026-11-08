"""--fail-on-alert / --json on budgets and anomalies (for cron jobs)."""

import json
from datetime import datetime, timedelta, timezone

from click.testing import CliRunner

from agentfin import ledger
from agentfin.cli import main


def _event(conn, key, ts, cost, agent="runner"):
    ledger.insert_event(conn, {
        "idem_key": key, "ts": ts, "provider": "openai", "model_raw": "gpt-4o",
        "input_tokens": 0, "output_tokens": 0, "cost_micro_usd": cost,
        "agent": agent, "team": "platform", "task": "job",
    })


def _run(tmp_path, *args):
    return CliRunner().invoke(main, ["--config-dir", str(tmp_path), *args])


def test_budgets_fail_on_alert(tmp_path):
    conn = ledger.connect(tmp_path / "agentfin.db")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _event(conn, "big", now, 50_000_000)  # $50 against a $1 cap
    conn.commit()
    conn.close()
    (tmp_path / "budgets.yaml").write_text(
        "budgets:\n  - scope: team:platform\n    monthly_usd: 1\n", encoding="utf-8")
    for args in (["budgets"], ["budgets", "check"]):
        assert _run(tmp_path, *args).exit_code == 0
        assert _run(tmp_path, *args, "--fail-on-alert").exit_code == 1
        res = _run(tmp_path, *args, "--json")
        assert res.exit_code == 0
        assert json.loads(res.output)[0]["alert"] is True


def test_budgets_fail_on_alert_ok_when_under(tmp_path):
    (tmp_path / "budgets.yaml").write_text(
        "budgets:\n  - scope: team:platform\n    monthly_usd: 100\n", encoding="utf-8")
    assert _run(tmp_path, "budgets", "--fail-on-alert").exit_code == 0


def test_anomalies_fail_on_alert_and_json(tmp_path):
    conn = ledger.connect(tmp_path / "agentfin.db")
    end = datetime.now(timezone.utc) - timedelta(days=1)
    for i in range(20):
        day = (end - timedelta(days=19 - i)).strftime("%Y-%m-%dT12:00:00Z")
        _event(conn, f"d{i}", day, 1_000_000)
    _event(conn, "spike", datetime.now(timezone.utc).strftime("%Y-%m-%dT12:00:00Z"),
           10_000_000)
    conn.commit()
    conn.close()
    res = _run(tmp_path, "anomalies", "--json", "--fail-on-alert")
    assert res.exit_code == 1
    assert json.loads(res.output)[0]["scope"] == "agent=runner"
    # recorded alert is in its 24h cooldown now: nothing returned, exit 0
    res = _run(tmp_path, "anomalies", "--json", "--fail-on-alert")
    assert res.exit_code == 0 and json.loads(res.output) == []


def test_anomalies_default_exit_zero(tmp_path):
    ledger.connect(tmp_path / "agentfin.db").close()
    res = _run(tmp_path, "anomalies", "--fail-on-alert")
    assert res.exit_code == 0 and "no anomalies" in res.output
