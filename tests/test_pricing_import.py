import json
from pathlib import Path

import yaml
from click.testing import CliRunner

from agentfin import pricing
from agentfin.cli import main

FIXTURE = Path(__file__).parent / "fixtures" / "litellm_prices.json"


def test_import_litellm_counts_and_rates():
    merged, added, skipped = pricing.import_litellm(FIXTURE, {}, None, False)
    assert (added, skipped) == (2, 1)
    assert merged["openai:gpt-4o"] == {"input": 2.5, "output": 10.0}
    assert merged["anthropic:claude-sonnet-4-5"] == {
        "input": 3.0, "output": 15.0, "cache_read": 0.3, "cache_write": 3.75,
    }


def test_import_litellm_keeps_existing_unless_overwrite():
    existing = {"openai:gpt-4o": {"input": 9.0, "output": 9.0}}
    merged, added, _ = pricing.import_litellm(FIXTURE, existing, None, False)
    assert merged["openai:gpt-4o"] == {"input": 9.0, "output": 9.0}
    assert existing == {"openai:gpt-4o": {"input": 9.0, "output": 9.0}}
    assert added == 1
    merged, _, _ = pricing.import_litellm(FIXTURE, existing, None, True)
    assert merged["openai:gpt-4o"]["input"] == 2.5


def test_import_litellm_match_filter():
    merged, added, _ = pricing.import_litellm(FIXTURE, {}, "claude", False)
    assert list(merged) == ["anthropic:claude-sonnet-4-5"] and added == 1


def test_cli_pricing_import_litellm(tmp_path):
    res = CliRunner().invoke(
        main, ["--config-dir", str(tmp_path), "pricing", "import-litellm", str(FIXTURE)]
    )
    assert res.exit_code == 0, res.output
    assert "added 2, kept 0 existing, skipped 1 (no token price)" in res.output
    skus = yaml.safe_load((tmp_path / "pricing.yaml").read_text(encoding="utf-8"))["skus"]
    assert skus["anthropic:claude-sonnet-4-5"]["input"] == 3.0
    assert json.loads(FIXTURE.read_text())  # fixture untouched / valid
