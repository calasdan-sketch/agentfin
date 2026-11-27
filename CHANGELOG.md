# Changelog

## 0.2.1 - 2026-11-27

- Fix: the anomaly "probable cause" ranked tasks across the whole ledger instead of
  the agent that spiked. It now looks only at the spiking agent.
- New: `agentfin demo` shows a report on synthetic data using temp files.
- New: `python -m agentfin` works.
- An empty ledger now prints a hint on how to add data.
