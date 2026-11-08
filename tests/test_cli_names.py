"""Command names must not depend on Click's `_cmd` suffix stripping (8.2+)."""

from click.testing import CliRunner

from agentfin.cli import main


def test_documented_command_names_registered():
    assert {"reconcile", "dashboard", "doctor", "reprice"} <= set(main.commands)


def test_dashboard_runs(tmp_path):
    out = tmp_path / "d.html"
    res = CliRunner().invoke(
        main, ["--config-dir", str(tmp_path), "dashboard", "--out", str(out)]
    )
    assert res.exit_code == 0, res.output
    assert out.exists()
