"""Round 2: --version, clean error on bad input, ROI column spacing."""

from click.testing import CliRunner

import agentfin
from agentfin.cli import main


def _run(tmp_path, *args):
    return CliRunner().invoke(main, ["--config-dir", str(tmp_path), *args])


def test_version_flag():
    res = CliRunner().invoke(main, ["--version"])
    assert res.exit_code == 0
    assert agentfin.__version__ in res.output


def test_bad_input_is_clean_error_and_ingests_nothing(tmp_path):
    good = '{"ts":"2026-10-19T09:00:00Z","model":"m","input_tokens":1,"message_id":"a"}'
    f = tmp_path / "bad.jsonl"
    f.write_text(good + "\nnot json\n", encoding="utf-8")
    res = _run(tmp_path, "ingest", str(f))
    assert res.exit_code == 1
    assert isinstance(res.exception, SystemExit)
    assert "bad.jsonl" in res.output
    assert "Nothing was ingested" in res.output
    from agentfin import ledger
    conn = ledger.connect(tmp_path / "agentfin.db")
    assert conn.execute("SELECT COUNT(*) FROM usage_events").fetchone()[0] == 0


def test_bad_number_and_timestamp_are_clean_errors(tmp_path):
    for body in ('{"ts":"garbage","model":"x"}',
                 '{"ts":"2026-10-19T09:00:00Z","model":"x","input_tokens":"abc"}'):
        f = tmp_path / "b.jsonl"
        f.write_text(body + "\n", encoding="utf-8")
        res = _run(tmp_path, "ingest", str(f))
        assert res.exit_code == 1 and isinstance(res.exception, SystemExit)
        assert "Error" in res.output


def test_roi_columns_do_not_run_together(tmp_path):
    from agentfin import ledger, outcomes
    conn = ledger.connect(tmp_path / "agentfin.db")
    ledger.insert_event(conn, {
        "idem_key": "k", "ts": "2026-10-19T09:00:00Z", "provider": "openai",
        "model_raw": "gpt-4o", "input_tokens": 0, "output_tokens": 0,
        "cost_micro_usd": 1200, "agent": "a", "team": "t", "task": "refactor"})
    outcomes.tag_outcome(conn, "refactor", "hours_saved", 4.0, "")
    conn.commit()
    conn.close()
    out = _run(tmp_path, "outcomes", "roi").output
    row = [ln for ln in out.splitlines() if ln.startswith("refactor")][0]
    import re
    assert re.search(r"\$\d[\d,.]*\s+\$\d[\d,.]*\s+\S+x$", row)
