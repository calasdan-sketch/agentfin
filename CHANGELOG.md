# Changelog

## 0.2.2 - 2026-11-27

- New: `agentfin --version`.
- Fix: a malformed line (bad JSON, bad number, unreadable timestamp) now stops `ingest`
  with a plain error naming the file and stores nothing from that run. It used to print a
  Python traceback.
- Fix: the `outcomes roi` columns no longer run together when numbers are large.
- Fix: the dashboard now escapes day labels and shows the real version, not "v1".
- Docs: README says redaction covers the metadata of each record, not the agent/task/team tags.

## 0.2.1 - 2026-11-27

- Fix: the anomaly "probable cause" ranked tasks across the whole ledger instead of
  the agent that spiked. It now looks only at the spiking agent.
- New: `agentfin demo` shows a report on synthetic data using temp files.
- New: `python -m agentfin` works.
- An empty ledger now prints a hint on how to add data.
