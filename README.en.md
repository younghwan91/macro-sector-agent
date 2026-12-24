<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/brand/wordmark-dark.svg">
  <img alt="macro-sector-agent" src="docs/images/brand/wordmark-light.svg" width="327" height="52">
</picture>

# macro-sector-agent

**A top-down US equity research pipeline that asks not "what should I buy?" but "which industry is forgotten right now?"**

Finds forgotten themes, separates cyclical troughs from structural decay, and organizes stocks that survive hard exclusions alongside decision-ready context.

[![CI](https://github.com/younghwan91/macro-sector-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/younghwan91/macro-sector-agent/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-younghwan--chae-0A66C2?logo=linkedin&logoColor=white)](https://www.linkedin.com/in/younghwan-chae/)

[Guide](docs/guide.en.md) · [CLI Reference](docs/cli-reference.md) · [Daily Run](docs/18-daily-run.en.md) · [한국어](README.md)

</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.png">
  <img alt="Annual relative performance vs. market heatmap — 18 US industry themes, 1999–2026" src="docs/images/hero-light.png" width="100%">
</picture>

<p align="center"><sub>Annual relative performance vs. market heatmap across 18 US industry themes (1999–2026)</sub></p>

## Getting Started

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). The commands below run without `make`, and CI runs `uv sync`, `msa doctor`, and tests on Windows (PowerShell) on every pull request.

```bash
git clone https://github.com/younghwan91/macro-sector-agent
cd macro-sector-agent
uv sync                          # Install dependencies (make install)
uv run msa doctor                # Check what this machine can run
uv run msa demo                  # Run the full daily pipeline on a synthetic store, no keys or data
```

`msa demo` builds a synthetic store of 6 fake themes and 48 tickers and runs the same code as the real daily run (scan → top themes → hard exclusions → triage → digest), printing the digest. Only LLM screening and network verification are off. `--out <dir>` keeps the synthetic store and outputs. `uv run python scripts/demo.py` shows the LLM screening report format from recorded responses. **Both demos use fake data** and only show the output format. CLI messages and reports are in Korean.

### What you can run with what you have

| You have | You can run | Notes |
|---|---|---|
| Python and uv only | `msa doctor` · `msa demo` · L3 replay demo · tests (`uv run pytest -m "not data and not net"`) · `msa journal` | Demo data is all fake |
| + DuckDB store | `msa scan` · `msa picks` · `msa run daily --no-research --no-audit` · `msa backtest l1` (`l1-structures` · `l4` · `l4-structures`) | The store can currently be built only with a paid Sharadar subscription, ingested by `opt-factor ingest` from [portfolio-research](https://github.com/younghwan91/portfolio-research); checks to run after loading are in [data contract §6](docs/08-data-contract.md). Free-data ingestion is [planned](docs/superpowers/plans/2026-12-06-accessibility-roadmap.md) |
| + `claude` CLI or `ANTHROPIC_API_KEY` | `msa research` · `msa regime` · `msa balance` · `msa stock-notes` · `msa run daily` (with research and evidence audit) · `msa run monthly --provider claude_code` | Needs the store too. The default is the local `claude` CLI (no API credits). `run monthly` does not call an LLM unless `--provider` is passed. With only an API key, add `--provider anthropic` to each command; research in `run daily` needs the `claude` CLI |
| + `FRED_API_KEY` (free) | `msa data fred-fetch` | When set, `msa scan` and `msa picks` also fetch any series missing from cache. Without it, only series absent from the committed cache (`state/physical/fred/`) stay `data_missing` |

`msa run daily` writes theme rankings and stock shortlists to `state/daily/<date>/digest.md`. `triage.csv` in the same folder holds the reading-order table, and step-by-step results are written to `state/runs/<date>/daily-report.md`. See the [Guide](docs/guide.en.md#directory-structure) and [Architecture](ARCHITECTURE.md) for the directory layout, environment variables, and `state/` configuration.

## What It Does

| Stage | Role | Owner |
|---|---|---|
| **L0 Data** | Loads Sharadar and FRED data into a PIT DuckDB store | Code |
| **L1 Scoreboard** | Ranks 134 theme buckets by neglect and capital-cycle turn | Code |
| **L3 Value-Trap Screener** | Evaluates supply destruction and demand durability with 4 roles | LLM |
| **L4 · P1 Shortlist & Triage** | Applies runway, leverage, and maturity-wall exclusions, then orders reading | Code |
| **L5 · L6 Portfolio & Ops** | Computes weights, entry ladders, and stops for human picks, plus journaling | SOCP · Code |
| **Final Decision** | Selects tickers and chart entry timing from the shortlist | Human |

## Key Results

Pre-registered gates run as declared, failures recorded as they came out. These measure the score's predictive power (rank-IC), not strategy returns.

- **L1 scoreboard: FAIL.** Mean 12M rank-IC since 2011 is +0.048, 95% CI [−0.024, +0.123], indistinguishable from zero. Demoted to an observation indicator. ([docs/backtest-l1.md](docs/backtest-l1.md))
- **L4 stock selection: FAIL.** Within-theme IC of `rank_score` is +0.0144 [−0.0008, +0.0266] on the same window. Axes S and M work, T works in reverse; hard filters are survival filters, not alpha. ([docs/backtest-l4.md](docs/backtest-l4.md))
- DSR counting every cell tried is about 0.02, so weights stay as declared rather than being tuned to the results. ([docs/rules.md](docs/rules.md))

## Design Principles

- **Weights are never tuned by search.** Every constant lives with its rationale in `src/msa/basis.py`; parameter sweeps and grid searches are forbidden.
- **The LLM only screens themes.** Deterministic code handles stock filtering and ordering to keep fame bias out of shortlists.
- **No claims without sources or invalidations.** Schemas reject any thesis whose `evidence` or `invalidations` list is empty.

## Caveats

- **Not investment advice.** Outputs are measurements and explicit assumptions; a human makes and executes every trade.
- **No performance numbers are advertised.** Expected returns, win rates, and strategy CAGR or Sharpe appear neither here nor in reports.
- **Validated by pre-registration and prospective logs.** L1 and L4 use pre-registered backtests for predictive power, while L3 and L5 rely on the append-only `journal/` and rejection ledger.

## Docs

| Doc | What's Inside |
|---|---|
| [Architecture](ARCHITECTURE.md) | Data flow, module dependencies, external APIs, and environment variables |
| [Guide](docs/guide.en.md) | 20,931-ticker funnel, full architecture, sample output, run cadences, directory layout & config |
| [Rules](docs/rules.md) | Full text of absolute rules §1–§8 and PIT conventions |
| [CLI Reference](docs/cli-reference.md) | `msa` subcommands, flags, artifact paths, exit codes |
| [Daily Run Guide](docs/18-daily-run.en.md) | Day-to-day operations and how to read the digest |
| [Validation Gates](docs/10-validation.md) | DSR/PBO backtest gates and prospective verification |
| [Basis Registry](docs/24-basis-registry.md) | Rationale for every declared threshold and weight |

## More by the Same Author

- [kiwoom-client](https://github.com/younghwan91/kiwoom-client) — unofficial Kiwoom REST API client for Python and AI agents (182 endpoints, MCP server)
- [fin-checkup](https://github.com/younghwan91/fin-checkup) — free traffic-light reading of Korean listed-company financials, with formulas and thresholds
- [portfolio-research](https://github.com/younghwan91/portfolio-research) — US equity factor research that charges for its own search (DSR/PBO gate, rejections published)
- [sector-flow](https://github.com/younghwan91/sector-flow) — net buying by investor type as one sector map

## Contributing & Support

- **Bug reports and feature requests:** Open an issue on [GitHub Issues](https://github.com/younghwan91/macro-sector-agent/issues).
- **Code contributions:** See [CONTRIBUTING.md](CONTRIBUTING.md) (Korean) for setup and the changes this repo does not accept.
- **Author:** **Younghwan Chae** · [GitHub @younghwan91](https://github.com/younghwan91) · [LinkedIn](https://www.linkedin.com/in/younghwan-chae/)

## License

MIT — [LICENSE](LICENSE).
