"""agentfin CLI."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click
import yaml

from . import (
    __version__,
    anomalies,
    attribution,
    budgets,
    dashboard,
    ledger,
    outcomes,
    pricing,
    reconcile,
    reports,
)
from .adapters.base import IngestContext
from .adapters.gateway import GatewayAdapter
from .adapters.jsonl import JsonlAdapter
from .adapters.provider import ProviderAdapter

ADAPTERS = {
    "jsonl": JsonlAdapter(),
    "provider": ProviderAdapter(),
    "gateway": GatewayAdapter(),
}

DEFAULT_DB = "agentfin.db"
DEFAULT_DIR = Path(".agentfin")


def _paths(db, config_dir):
    cfg = Path(config_dir) if config_dir else DEFAULT_DIR
    return {
        "db": db or str(cfg / DEFAULT_DB),
        "pricing": cfg / "pricing.yaml",
        "rules": cfg / "rules.yaml",
        "budgets": cfg / "budgets.yaml",
        "config": cfg / "config.yaml",
    }


def _load_config(paths) -> dict:
    p = paths["config"]
    if p.exists():
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return {}


def _fx_convert(micro, currency, fx_rates) -> tuple[str, bool]:
    """Convert micro-USD to display currency. Returns (formatted, is_estimate)."""
    if micro is None:
        return "UNPRICED", False
    usd = micro / 1_000_000
    if not currency or currency.upper() == "USD":
        return f"${usd:,.2f}", False
    rate = (fx_rates or {}).get(currency.upper())
    if not rate:
        return f"${usd:,.2f} USD (no FX rate for {currency})", False
    return f"{usd * rate:,.2f} {currency.upper()}*", True


@click.group()
@click.version_option(__version__, prog_name="agentfin")
@click.option("--db", default=None, help="SQLite db path")
@click.option("--config-dir", default=None, help="Config dir (pricing/rules/budgets)")
@click.pass_context
def main(ctx, db, config_dir):
    """Agent FinOps: who spent what on AI agents, and was it worth it.

    
    First run:   agentfin demo        (synthetic data, touches none of yours)
    Your data:   agentfin init, then agentfin ingest --adapter provider usage.jsonl
    Then:        agentfin report --by team, agentfin anomalies, agentfin budgets
    """
    # Windows pipes/redirects default to cp1252, which can't encode the
    # report glyphs (arrows, emoji); emit UTF-8 instead of crashing.
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if enc != "utf8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ctx.ensure_object(dict)
    paths = _paths(db, config_dir)
    ctx.obj["paths"] = paths
    ctx.obj["config"] = _load_config(paths)


@main.command()
@click.option("--config-dir", default=str(DEFAULT_DIR))
@click.option("--force", is_flag=True,
              help="overwrite existing config files (default: refuse)")
def init(config_dir, force):
    """Scaffold config files and an empty ledger."""
    cfg = Path(config_dir)
    cfg.mkdir(parents=True, exist_ok=True)
    files = {
        "pricing.yaml": pricing.DEFAULT_PRICING,
        "rules.yaml": attribution.DEFAULT_RULES,
        "budgets.yaml": budgets.DEFAULT_BUDGETS,
        "config.yaml": (
            "# display_currency: USD  (FX shown as estimate, marked *)\n"
            "# fx:\n#   CAD: 1.36\n#   EUR: 0.92\n"
            "display_currency: USD\nfx: {}\nredact_keys: []\n"
        ),
    }
    existing = [name for name in files if (cfg / name).exists()]
    if existing and not force:
        raise click.ClickException(
            f"refusing to overwrite existing config: {', '.join(existing)} "
            "(use --force to overwrite)"
        )
    for name, content in files.items():
        (cfg / name).write_text(content, encoding="utf-8")
    conn = ledger.connect(cfg / DEFAULT_DB)
    conn.close()
    click.echo(f"initialized agentfin in {cfg}")


def _demo_lines(days: int = 20) -> list[str]:
    """Deterministic synthetic usage: 3 teams, steady spend, one runaway agent on the last day."""
    from datetime import datetime, timedelta, timezone

    today = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    plan = [  # team, agent, task, provider, model, calls/day, input, output
        ("platform", "claude-code", "pr-review", "anthropic", "claude-sonnet-4-5", 6, 9000, 900),
        ("platform", "ci-bot", "triage", "openai", "gpt-4o-mini", 10, 3000, 300),
        ("support", "helpdesk", "ticket-reply", "openai", "gpt-4o", 5, 2500, 500),
    ]
    out = []
    for d in range(days):
        ts = (today - timedelta(days=days - 1 - d)).isoformat()
        for team, agent, task, prov, model, calls, tin, tout in plan:
            n = calls + (d % 3)  # a little wobble so the baseline is not flat
            for i in range(n):
                out.append(json.dumps({
                    "id": f"demo-{d}-{agent}-{i}", "ts": ts, "provider": prov, "model": model,
                    "input_tokens": tin, "output_tokens": tout,
                    "team": team, "agent": agent, "task": task,
                }))
        if d == days - 1:  # the Monday-morning surprise
            for i in range(60):
                out.append(json.dumps({
                    "id": f"demo-spike-{i}", "ts": ts, "provider": "anthropic",
                    "model": "claude-opus-4-1", "input_tokens": 60000, "output_tokens": 4000,
                    "team": "platform", "agent": "claude-code", "task": "retry-storm",
                }))
    return out


@main.command()
def demo():
    """See agentfin work on built-in synthetic data (touches no files of yours)."""
    import tempfile

    click.echo("agentfin demo: synthetic usage for 3 teams over 20 days. Not your data.")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        cfg, db, src = Path(tmp) / "cfg", str(Path(tmp) / "demo.db"), Path(tmp) / "usage.jsonl"
        src.write_text(chr(10).join(_demo_lines()) + chr(10), encoding="utf-8")
        base = ["--config-dir", str(cfg), "--db", db]
        steps = [
            (["init", "--config-dir", str(cfg)], None),
            (base + ["ingest", str(src)], None),
            (base + ["report", "--by", "team"], "Spend by team"),
            (base + ["anomalies"], "Anomaly check (which agent caused the spike?)"),
        ]
        for args, title in steps:
            if title:
                click.echo(chr(10) + title + ":")
            main.main(args=args, prog_name="agentfin", standalone_mode=False)
    click.echo(chr(10) + "Next: agentfin init, then agentfin ingest your-usage.jsonl")


@main.command()
@click.argument("files", nargs=-1, required=True, type=click.Path(exists=True))
@click.option("--adapter", type=click.Choice(sorted(ADAPTERS)), default="jsonl")
@click.option("--no-redact", is_flag=True, help="disable PII redaction (not recommended)")
@click.pass_context
def ingest(ctx, files, adapter, no_redact):
    """Ingest usage records (JSONL files) into the ledger."""
    paths = ctx.obj["paths"]
    config = ctx.obj["config"]
    conn = ledger.connect(paths["db"])
    ictx = IngestContext(
        conn,
        pricing.load_pricing(paths["pricing"]),
        attribution.load_rules(paths["rules"]),
        redact_keys=set(config.get("redact_keys") or []),
        no_redact=no_redact,
    )
    for f in files:
        n = 0
        try:
            with open(f, encoding="utf-8") as fh:
                for n, event in enumerate(ADAPTERS[adapter].parse(fh), 1):
                    ictx.emit(event)
        except (ValueError, TypeError, AttributeError) as exc:
            # ValueError covers bad JSON, bad numbers and bad timestamps.
            conn.rollback()
            conn.close()
            raise click.ClickException(
                f"{f}: {exc} (bad record after {n} good ones). "
                "Nothing was ingested; fix the file and re-run."
            ) from exc
    ictx.commit()
    conn.close()
    click.echo(
        f"ingested {ictx.inserted} events "
        f"({ictx.duplicates} duplicates skipped, {ictx.unpriced} unpriced)"
    )


def _money(ctx, micro):
    config = ctx.obj["config"]
    text, _ = _fx_convert(
        micro, config.get("display_currency", "USD"), config.get("fx")
    )
    return text


@main.command()
@click.option("--by", "by", type=click.Choice(sorted(reports.DIMENSIONS)), default="team")
@click.option("--from", "date_from", default=None)
@click.option("--to", "date_to", default=None)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def report(ctx, by, date_from, date_to, as_json):
    """Cost report grouped by agent, task, team, model, provider, or sku."""
    conn = ledger.connect(ctx.obj["paths"]["db"])
    rows = reports.summary(conn, by, date_from, date_to)
    conn.close()
    if as_json:
        click.echo(json.dumps(rows, indent=2, default=str))
        return
    config = ctx.obj["config"]
    currency = (config.get("display_currency") or "USD").upper()
    click.echo(f"{'dim':<28}{'cost':>14}{'events':>10}  notes")
    if currency != "USD":
        click.echo(f"(costs converted to {currency}; * = FX estimate, not accounting truth)")
    if not rows:
        click.echo(
            "No usage ingested yet. Try `agentfin demo` to see a sample report, or "
            "`agentfin init` then `agentfin ingest your-usage.jsonl`."
        )
        return
    click.echo("-" * 60)
    for r in rows:
        note = "UNPRICED events!" if r["unpriced_events"] else ""
        click.echo(
            f"{str(r['dim']):<28}{_money(ctx, r['cost_micro_usd']):>14}"
            f"{r['events']:>10}  {note}"
        )


@main.command()
@click.option("--by", "dimension", type=click.Choice(sorted(reports.DIMENSIONS)),
              default=None, help="scope to one dimension value")
@click.option("--value", default=None, help="scope value, e.g. --by team --value platform")
@click.option("--days", default=30, type=int)
@click.pass_context
def trends(ctx, dimension, value, days):
    """Daily spend trend (ASCII bars)."""
    conn = ledger.connect(ctx.obj["paths"]["db"])
    series = reports.daily_series(conn, dimension, value, days=days)
    conn.close()
    if not series:
        click.echo("no data")
        return
    peak = max(r["cost_micro_usd"] or 0 for r in series) or 1
    for r in series:
        bar = "█" * int(40 * (r["cost_micro_usd"] or 0) / peak)
        click.echo(f"{r['day']}  {bar:<40} {_money(ctx, r['cost_micro_usd'])}")


@main.command("anomalies")
@click.option("--by", "dimension", type=click.Choice(sorted(reports.DIMENSIONS)),
              default="agent", show_default=True)
@click.option("--days", default=45, type=int)
@click.option("--json", "as_json", is_flag=True)
@click.option("--fail-on-alert", is_flag=True, help="exit 1 if any alert (for cron)")
@click.pass_context
def detect_anomalies(ctx, dimension, days, as_json, fail_on_alert):
    """Detect spend anomalies with probable cause."""
    conn = ledger.connect(ctx.obj["paths"]["db"])
    alerts = anomalies.detect(conn, dimension=dimension, days=days)
    conn.close()
    if as_json:
        click.echo(json.dumps(alerts, indent=2, default=str))
    elif not alerts:
        click.echo("no anomalies detected")
    else:
        for a in alerts:
            click.echo(
                f"⚠ {a['scope']} on {a['day']}: {_money(ctx, a['spend_micro_usd'])} "
                f"= {a['multiple']}x median baseline (z={a['z']})"
            )
            for c in a["probable_cause"][:3]:
                click.echo(f"    · {c['task']}: {_money(ctx, c['cost_micro_usd'])}")
    if alerts and fail_on_alert:
        ctx.exit(1)


@main.command("alerts")
@click.option("--dismiss", default=None, help="dismiss an alert by key")
@click.pass_context
def alerts_cmd(ctx, dismiss):
    """List (or dismiss) fired alerts."""
    conn = ledger.connect(ctx.obj["paths"]["db"])
    if dismiss:
        ok = anomalies.dismiss(conn, dismiss)
        click.echo("dismissed" if ok else "no such alert")
    else:
        for a in anomalies.list_alerts(conn):
            flag = "dismissed" if a["dismissed"] else "ACTIVE"
            click.echo(f"[{flag}] {a['alert_key']} fired {a['fired_at']}")
    conn.close()


@main.group("budgets", invoke_without_command=True)
@click.option("--json", "as_json", is_flag=True)
@click.option("--fail-on-alert", is_flag=True, help="exit 1 if any alert (for cron)")
@click.pass_context
def budgets_grp(ctx, as_json, fail_on_alert):
    """Budget management. Bare `budgets` shows status (same as `budgets check`)."""
    if ctx.invoked_subcommand is None:
        _budgets_check(ctx, as_json, fail_on_alert)


def _budgets_check(ctx, as_json=False, fail_on_alert=False):
    """Show budget status with month-end forecast (alerts fire on forecast)."""
    conn = ledger.connect(ctx.obj["paths"]["db"])
    blist = budgets.load_budgets(ctx.obj["paths"]["budgets"])
    # check() is idempotent and persists alert state.
    results = budgets.check(conn, blist)
    conn.close()
    if as_json:
        click.echo(json.dumps(results, indent=2, default=str))
    else:
        _print_budgets(ctx, results)
    if fail_on_alert and any(r["alert"] for r in results):
        ctx.exit(1)


def _print_budgets(ctx, results):
    if not results:
        click.echo("no budgets configured (see budgets.yaml, or `budgets set`)")
        return
    for r in results:
        status = "🔴 ALERT: forecast over budget" if r["alert"] else "🟢 ok"
        lowconf = " (low confidence: <3 days of data)" if r.get(
            "forecast_low_confidence"
        ) else ""
        click.echo(
            f"{r['scope']}: spent {_money(ctx, r['spent_micro_usd'])} / "
            f"${r['monthly_usd']:,.0f} budget · forecast "
            f"{_money(ctx, r['forecast_micro_usd'])} "
            f"({r['forecast_pct_of_budget']}%){lowconf} {status}"
        )


@budgets_grp.command("check")
@click.option("--json", "as_json", is_flag=True)
@click.option("--fail-on-alert", is_flag=True, help="exit 1 if any alert (for cron)")
@click.pass_context
def budgets_check_cmd(ctx, as_json, fail_on_alert):
    """Show budget status with month-end forecast."""
    _budgets_check(ctx, as_json, fail_on_alert)


@budgets_grp.command("set")
@click.argument("scope")
@click.argument("monthly_usd", type=float)
@click.option("--alert-at", "alert_at", type=float, default=0.8, show_default=True,
              help="fraction of forecasted month-end spend that triggers an alert")
@click.pass_context
def budgets_set_cmd(ctx, scope, monthly_usd, alert_at):
    """Set a monthly budget cap, e.g. `budgets set team:platform 500`.

    SCOPE looks like team:platform, agent:worker-1, or task:nightly-eval.
    """
    dim, sep, value = scope.partition(":")
    if not sep or not value or dim not in ("team", "agent", "task"):
        raise click.BadParameter(
            "scope must look like team:platform, agent:worker-1, or task:nightly-eval"
        )
    if monthly_usd <= 0:
        raise click.BadParameter("monthly_usd must be positive")
    if not 0 < alert_at <= 1:
        raise click.BadParameter("--alert-at must be in (0, 1]")
    paths = ctx.obj["paths"]
    blist = budgets.load_budgets(paths["budgets"])
    entry = {"scope": scope, "monthly_usd": monthly_usd, "alert_at": alert_at}
    for i, b in enumerate(blist):
        if b.get("scope") == scope:
            blist[i] = entry
            break
    else:
        blist.append(entry)
    budgets.save_budgets(paths["budgets"], blist)
    click.echo(
        f"set budget {scope}: ${monthly_usd:,.2f}/mo, "
        f"alert at {alert_at:.0%} of forecasted spend"
    )


@main.group("outcomes", invoke_without_command=True)
@click.pass_context
def outcomes_grp(ctx):
    """Outcome tagging and cost-per-outcome ROI. Bare `outcomes` shows ROI."""
    if ctx.invoked_subcommand is None:
        _roi_report(ctx)


def _tag_outcome(ctx, task, kind, value, note):
    conn = ledger.connect(ctx.obj["paths"]["db"])
    outcomes.tag_outcome(conn, task, kind, value, note)
    conn.close()
    click.echo(f"tagged outcome on task '{task}': {kind}={value}")


def _roi_report(ctx):
    conn = ledger.connect(ctx.obj["paths"]["db"])
    rows = outcomes.roi_report(conn)
    conn.close()
    if not rows:
        click.echo("no cost or outcome data yet")
        return
    click.echo(f"{'task':<28}{'cost':>12}{'value':>14}{'roi':>12}")
    click.echo("-" * 66)
    for r in rows:
        roi_s = "∞" if r["roi"] == float("inf") else f"{r['roi']:.2f}x"
        click.echo(
            f"{r['task']:<28}{_money(ctx, r['cost_micro_usd']):>12}"
            f"{_money(ctx, r['value_micro_usd']):>14}{roi_s:>12}"
        )


@outcomes_grp.command("tag")
@click.argument("task")
@click.option("--kind", type=click.Choice(["revenue", "hours_saved", "tickets", "custom"]),
              default="revenue")
@click.option("--value", type=float, required=True,
              help="USD for revenue/custom; units for hours_saved/tickets")
@click.option("--note", default="")
@click.pass_context
def outcomes_tag_cmd(ctx, task, kind, value, note):
    """Tag a task with a monetized business outcome."""
    _tag_outcome(ctx, task, kind, value, note)


@outcomes_grp.command("roi")
@click.pass_context
def outcomes_roi_cmd(ctx):
    """Cost-per-outcome and ROI per task."""
    _roi_report(ctx)


# Backwards-compatible aliases for the pre-group command names.
@main.command("outcome", hidden=True)
@click.argument("task")
@click.option("--kind", type=click.Choice(["revenue", "hours_saved", "tickets", "custom"]),
              default="revenue")
@click.option("--value", type=float, required=True,
              help="USD for revenue/custom; units for hours_saved/tickets")
@click.option("--note", default="")
@click.pass_context
def outcome_compat_cmd(ctx, task, kind, value, note):
    """Tag a task with a monetized business outcome (alias: outcomes tag)."""
    _tag_outcome(ctx, task, kind, value, note)


@main.command("roi", hidden=True)
@click.pass_context
def roi_compat_cmd(ctx):
    """Cost-per-outcome and ROI per task (alias: outcomes roi)."""
    _roi_report(ctx)


@main.command("reconcile")
@click.argument("invoice_csv", type=click.Path(exists=True))
@click.pass_context
def reconcile_cmd(ctx, invoice_csv):
    """Reconcile ledger totals against a provider invoice CSV (sku, cost_usd)."""
    conn = ledger.connect(ctx.obj["paths"]["db"])
    try:
        result = reconcile.reconcile(conn, invoice_csv)
    except ValueError as exc:
        conn.close()
        raise click.ClickException(str(exc)) from None
    conn.close()
    for line in result["lines"]:
        flag = "✓" if line["match"] else "✗ VARIANCE"
        click.echo(
            f"{flag} {line['sku']}: ledger ${line['ledger_usd']:,.4f} vs "
            f"invoiced ${line['invoiced_usd']:,.4f} "
            f"(Δ ${line['variance_usd']:,.4f})"
        )
    click.echo(f"total variance: ${result['total_variance_usd']:,.4f}")


@main.command("dashboard")
@click.option("--out", default="agentfin-dashboard.html")
@click.option("--days", default=30, type=int)
@click.pass_context
def dashboard_cmd(ctx, out, days):
    """Export a static HTML dashboard."""
    conn = ledger.connect(ctx.obj["paths"]["db"])
    blist = budgets.load_budgets(ctx.obj["paths"]["budgets"])
    html_doc = dashboard.generate(conn, blist, days=days)
    conn.close()
    Path(out).write_text(html_doc, encoding="utf-8")
    click.echo(f"wrote {out}")


@main.group("pricing")
def pricing_grp():
    """Price book tools."""


@pricing_grp.command("import-litellm")
@click.argument("file", type=click.Path(exists=True, dir_okay=False))
@click.option("--match", "pattern", default=None, help="only models matching this regex")
@click.option("--overwrite", is_flag=True, help="replace rates of SKUs already in pricing.yaml")
@click.pass_context
def pricing_import_litellm_cmd(ctx, file, pattern, overwrite):
    """Import rates from a downloaded LiteLLM model_prices_and_context_window.json.

    Reads the local FILE only (no network). SKUs become <litellm_provider>:<model>.
    """
    path = ctx.obj["paths"]["pricing"]
    existing = pricing.load_pricing(path)
    try:
        merged, added, skipped = pricing.import_litellm(file, existing, pattern, overwrite)
    except (ValueError, AttributeError) as exc:
        raise click.ClickException(f"{file}: not a LiteLLM price map ({exc})") from None
    pricing.save_pricing(path, merged)
    kept = sum(1 for k, v in existing.items() if merged.get(k) is v)
    click.echo(
        f"added {added}, kept {kept} existing, skipped {skipped} (no token price). "
        f"Prices are a snapshot from {file}; verify against the provider page."
    )


@main.command()
@click.pass_context
def reprice(ctx):
    """Fill NULL (unpriced) costs using current pricing.yaml rates.

    Only touches events that were ingested before their SKU had a price —
    priced events are never rewritten, preserving ledger immutability."""
    paths = ctx.obj["paths"]
    conn = ledger.connect(paths["db"])
    rates = pricing.load_pricing(paths["pricing"])
    rows = conn.execute(
        """SELECT id, sku, input_tokens, cache_read_tokens, cache_write_tokens,
                  output_tokens FROM usage_events WHERE cost_micro_usd IS NULL"""
    ).fetchall()
    fixed = 0
    for r in rows:
        cost = pricing.cost_micro_usd(r["sku"], rates, dict(r))
        if cost is not None:
            conn.execute(
                "UPDATE usage_events SET cost_micro_usd = ? WHERE id = ?",
                (cost, r["id"]),
            )
            fixed += 1
    conn.commit()
    conn.close()
    click.echo(f"repriced {fixed} of {len(rows)} unpriced events")


@main.command()
@click.pass_context
def doctor(ctx):
    """Sanity checks: unpriced SKUs, unattributed events, data coverage."""
    conn = ledger.connect(ctx.obj["paths"]["db"])
    tot = reports.totals(conn)
    unpriced = conn.execute(
        "SELECT sku, COUNT(*) c FROM usage_events WHERE cost_micro_usd IS NULL "
        "GROUP BY sku ORDER BY c DESC"
    ).fetchall()
    unattributed = conn.execute(
        "SELECT COUNT(*) c FROM usage_events WHERE team = 'unassigned'"
    ).fetchone()["c"]
    span = conn.execute(
        "SELECT MIN(ts_utc) mn, MAX(ts_utc) mx FROM usage_events"
    ).fetchone()
    click.echo(f"events: {tot['events']:,}  span: {span['mn']} → {span['mx']}")
    click.echo(f"unpriced events: {tot['unpriced_events'] or 0:,}")
    for r in unpriced:
        click.echo(f"  · {r['sku']}: {r['c']:,} events (add to pricing.yaml)")
    click.echo(f"unattributed (team=unassigned): {unattributed:,}")
    # Cross-source double-ingest heuristic: identical token/timestamp/SKU
    # rows under different idempotency keys (e.g. gateway file + provider
    # export covering the same calls) would double-count spend.
    dupes = conn.execute(
        """SELECT ts_utc, sku, input_tokens, output_tokens, COUNT(*) c
           FROM usage_events
           GROUP BY ts_utc, sku, input_tokens, output_tokens,
                    cache_read_tokens, cache_write_tokens
           HAVING c > 1"""
    ).fetchall()
    if dupes:
        click.echo(
            f"⚠ {len(dupes)} groups of near-identical events under different "
            "idempotency keys — possible cross-source double-ingest. "
            "Ingest each source exactly once."
        )
    conn.close()
    if tot["unpriced_events"]:
        click.echo("tip: add the SKUs to pricing.yaml, then run `agentfin reprice` "
                   "to fill NULL costs from the new rates.")
