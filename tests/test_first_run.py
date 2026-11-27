"""First-run experience: python -m, empty-ledger hint, and the self-contained demo."""

import os
import subprocess
import sys

from click.testing import CliRunner

from agentfin.cli import main


def test_python_dash_m_runs():
    r = subprocess.run([sys.executable, "-m", "agentfin", "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "report" in r.stdout


def test_report_on_empty_ledger_points_to_next_step(tmp_path):
    res = CliRunner().invoke(main, ["--config-dir", str(tmp_path), "--db", str(tmp_path / "x.db"), "report"])
    assert res.exit_code == 0
    assert "No usage ingested yet" in res.output
    assert "agentfin demo" in res.output


def test_demo_shows_report_and_anomaly_and_leaves_cwd_clean(tmp_path):
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        res = CliRunner().invoke(main, ["demo"])
    finally:
        os.chdir(cwd)
    assert res.exit_code == 0, res.output
    assert "synthetic" in res.output.lower()
    assert "platform" in res.output          # a team row
    assert "anomal" in res.output.lower() or "⚠" in res.output
    assert not (tmp_path / ".agentfin").exists()  # demo never touches the user's ledger
