# 18. Daily Run — what to run when, and how to read what comes out

[한국어](18-daily-run.md) · English

Written 2026-08-25. The intended reader is **the person who will run this system to make money**.
The design rationale lives in each spec (`02` scan · `04` value trap · `05` agents · `06` stocks ·
`07` portfolio); this document holds only **order and judgment**.

CLI messages and reports are in Korean; Korean strings quoted below (for example `편입 가능`,
"portfolio eligible") are what the commands actually print.

---

## 0. What this system does and does not do

**It does:** group 19,717 US-listed stocks into 134 industry themes, ① find themes that have been
forgotten for a long time, ② judge whether each is at a *bottom* or *dying*, and ③ produce a
**list** of the stocks in that theme whose finances are holding up.

**It does not:** recommend stocks. Decide entry timing. Place orders (`CLAUDE.md` §8). Once you have
the list, **a human looks at the charts and decides what to buy and when.**

This is the whole division of roles:

| | Who | What |
|---|---|---|
| Theme selection | **System** | This is the system's first job |
| Trap screening | **System** | Whether a theme qualifies to be listed at all |
| Stock list | **System** | A deterministic layer picks it (`CLAUDE.md` §4) |
| **Reading order** | **System** | Sections + triage — which chart to open **first**. A reading order, **not what to buy** (2026-08-29) |
| **Overlap warning** | **System** | Whether the top of the list is bunched in one theme or one cluster (P4). **It only says so; it does not trim** |
| **Supply/demand thesis** | **System** | Is a demand/supply gap opening (L3.5 · rotation). **Not part of any score — it is a document to read** |
| **Sector gate chain** | **System** | Threads the six layers into one — where did it stop. **A chain of gates, not a weighted sum** |
| **Stock, timing, sizing** | **Human** | From charts and reward/risk |

---

## 1. Three commands

```bash
cd ~/git/macro-sector-agent

uv run msa scan --top 20                                    # ① today's theme ranking   (~2 min)
uv run msa research <theme> --record state/fixtures         # ② trap screening          (5–10 min)
uv run msa picks <theme>                                    # ③ stock list              (~10 s)
```

The order is fixed. **Never skip ② and go from ① straight to ③** — that is how you buy a value
trap. On 2026-08-24 `media_streaming`, #1 on the scoreboard, was blocked at ② as not eligible.

### ① `msa scan` — what it computes

It computes 6 blocks per theme. **A and B are eligibility conditions; C, E and F set the rank**
(S2 aggregation, `docs/12` §4.3):

| Block | Asks | Used as |
|---|---|---|
| **A** Neglect | How long has it been ignored (liquidity drained, time since peak) | `mean(A,B) ≥ 0.5` **eligibility** |
| **B** Volume exhaustion | Has everyone who wanted to sell already sold | 〃 |
| **C** Turn | Is it starting to turn now | Rank |
| **E** Financials | Are the balance sheets holding up | Rank |
| **F** Valuation | Is it cheap | Rank |
| **D** | (reference column) | |

**A high rank only means "the share price has been dead for a long time."** Companies that went
bust also have share prices that stay dead for a long time. That is why ② exists.

Output: `state/scans/<date>/` (`scoreboard.csv` · `indicators.csv` · `coverage.csv` · `meta.json`)

### ② `msa research` — the screener

Four agents each run their own web searches, and **confidence and gates are computed by Python.**
The agents supply only evidence (`CLAUDE.md` §3).

| Role | Job | Note |
|---|---|---|
| `supply_analyst` | Has supply shrunk (capex, closures, output cuts) | |
| `catalyst_analyst` | Is there a reason for it to turn now | |
| `bear` | **Isn't this just dead?** | **Gets no scoreboard** — so the rank cannot sway it (`BearInputs`) |
| `referee` | Rules on the other three | |

The screen comes down to one question:

> **The share price is dead — but has the actual use of the thing also fallen?**
>
> - Usage unchanged, only the price is dead → **forgotten** → candidate
> - Usage itself permanently lower → **dying** → out

Output: `state/theses/<date>/<theme>.thesis.yaml` · `.report.md` ·
`rejections-pending.yaml` · `contested.json`

### ③ `msa picks` — the list

It returns **every eligible stock** that passes the hard exclusions (E1–E6), equal-weighted within
the theme. The S·T·M axes and ranks come with it but **are not used for selection — they are
observation metrics** (`docs/15` test results).

> **Being on the list does not mean "judged not to be a trap"; it means "never went through that
> judgment".** There is no stock-level value-trap screen. Screening happens only at the theme
> level (②).

---

## 2. How to read what comes out

### The verdict of ② is two lines

```
cycle_confidence : 0.45
편입 가능        : False
```

(`편입 가능` is "portfolio eligible".)

- `cycle_confidence` **is recomputed by Python.** Just before saving, it is derived again from the
  file's own axis verdicts and compared; if they differ, **the save is refused** (`schema.py`
  `R_CONFIDENCE_RECOMPUTE`). Neither a person nor an agent can write it by hand.
- `편입 가능: False` → **drop that theme.** Drop it even if it ranked #1.
- Formula: `0.5 (base) ± per-axis terms`. Below 0.5 it is not eligible (`docs/07` C6).

### Exit codes

| Code | Meaning | What to do |
|---|---|---|
| 0 | Saved | Read the two verdict lines |
| **2** | **Schema not met — not saved** | **Not a failure.** The validator rejected a weak thesis. The error list tells you what it rejected |
| 3 | Provider error | The model call failed — run it again |

**`--decision-date`.** The decision date defaults to today, and whether evidence is from the future
is measured against that date. The scan date (`--asof`) is the day prices and financials stop, so
it normally lags by a few days — treating the two as the same rejects every real, recent document
as "future" (2026-08-25, happened 6/6). Set `--decision-date` explicitly only when reproducing a
past point in time.

Common causes of exit code 2: an invalidation condition that cannot be observed (something like
`"재평가"`, "re-evaluate"), an `action` outside the allowed values (`exit|halve|freeze_ladder`), and
**evidence dated after the reference date** (`R_EVIDENCE_FUTURE`). The last one actually caught 4
items on 2026-08-25 — the agents were writing **the date they searched** instead of the document's
publication date. **Never rewrite a date to something plausible. That is forgery.**

---

## 3. Money — which path costs what

| provider | Auth | Cost | Model |
|---|---|---|---|
| **`claude_code`** (default) | Subscription login | **0 API credits** | **sonnet** for all (high effort only for `bear` and `referee`) |
| `fixture` | None | **0 · offline** | None (replays recordings) |
| `mock` | None | 0 | None (synthetic) |
| `anthropic` | `ANTHROPIC_API_KEY` | **Uses credits** | **haiku only** (2026-08-25 instruction) |

**What "free" means exactly:** no new money goes out — it does not mean it costs nothing.
Subscription usage is consumed, and running a lot can hit the limit. Then you wait for time, not
for money.

**The trap you must know about:** if `ANTHROPIC_API_KEY` is in the environment, the `claude` CLI
**prefers it over the subscription login** — and then you are billed in credits. Claude Code
attaches a ~35k-token system prompt to every call, so one trivial call cost $0.09 (measured
2026-08-25). `ClaudeCodeProvider._child_env()` **removes** that key from the child process
environment. A regression would quietly spend money, so `test_l3_claude_code.py` checks it.
Details in `docs/05` §7.0–§7.1.

### Re-reading a verdict you already ran, for free

```bash
uv run msa research <theme> --provider fixture --fixtures state/fixtures
```

If you ran with `--record state/fixtures`, each role's output was saved. Replay is
**instant, offline and $0**, and **when you change a gate or the schema, you can recompute just the
verdict without calling the agents again.** This is the normal way to fix the screener.

---

## 4. Several themes at once

**Run one at a time.** On 2026-08-29 two batches at once killed all 4 runs on the rate limit
(exit code 3); run in sequence, they passed (`CLAUDE.md`).

```bash
for t in retail_department health_it home_improvement; do
  uv run msa research $t --record state/fixtures > /tmp/msa_$t.log 2>&1
done
grep -H "편입 가능\|cycle_confidence" /tmp/msa_*.log
```

**Why the round file needs a lock (fixed 2026-08-25).** `rejections-pending.yaml` is
read → modify → write. Without a lock, the theme that finishes later deletes the rejection rows of
the theme that finished earlier, **with no error**. `io.dir_lock()` (`fcntl.flock`) locks the round
directory. `contested.json` is a round-level aggregate, so it keeps the view of whichever process
wrote last — it does not get torn, but it may not be the latest.

**Some time does not shrink with parallelism.** Within one theme `supply`, `catalyst` and `bear` run
concurrently, but `referee` starts only after all three finish. Measured 2026-08-25 (6 themes at
once, opus batch): catalyst and supply 2–3 min → **bear 9 min** → referee. The bear was the
bottleneck of the whole round, which is why the subscription path's default model was lowered to
sonnet (`docs/05` §7.1).

---

## 5. Current limits of this system (not hidden)

1. **Axis 1 (physical demand) is declared for only 45/134 themes.** 27 of them have data, and
   **23** actually produce a verdict (cycle 12 · warning 11). The other 111 become `not_applicable`
   at screening; when both axis 1 and axis 3 are `not_applicable`, the gate lets the theme through
   but closes it as **not eligible** (`gates.py`). The 89 not even declared are those whose physical
   indicator does not exist as a public statistic (`media_streaming` viewing hours, `health_it`
   healthcare IT spending) or that are `source: manual` and need a person to enter them (18).
2. **Reference series are as stale as their publication lag.** Measured median 1 month, maximum
   4 months. They are carried forward up to 3 months and no further
   (`PHYSICAL_STALE_TOL_MONTHS`). How many months stale the value used for a verdict was is kept in
   the `unit_ref_lag_m` column of `indicators.csv`.
3. **The M3.5 gate is a FAIL** (`docs/backtest-l1.md`) — the composite score's rank-IC ≈ 0; only
   block C was effective. The scoreboard is "a device for narrowing candidates", not proven alpha.
   Performance figures are not advertised (`CLAUDE.md` §7).
4. **`daily_bars` is not dividend-adjusted** (splits are adjusted). Be careful with absolute-return
   backtests.
5. **Telegram is not configured** — `MSA_TELEGRAM_TOKEN` · `MSA_TELEGRAM_CHAT_ID`. Reports remain as
   files.
6. **Two remaining limits of `vcp_base`**: it does not require the contraction to be recent, and
   dry-up is a strict inequality with no threshold. The crash false positive was fixed on
   2026-08-25 (`docs/06` §4). The M axis is an observation metric and is not used for selection.
7. **What L5 cannot measure**: stock-specific volatility is not in the L4 feature table, so stocks in
   the same theme are treated as **correlation 1**. The case studies are empty, so the L_i
   (scenario loss) path never forms and C1 binds only on the volatility basis. There are no barbell
   labels, so the anchor weight is **not chosen but unmeasured**. All of this is written in the
   plan's warnings section every time.

---

## 6. How to keep the data current

**This repository does not load data.** `Store` opens with `duckdb.connect(read_only=True)`.
Loading happens elsewhere; this side only reads. So when "the scan looks wrong", the cause is
usually **a store that has fallen behind**, not a bug in this repository.

Data comes in four ways.

> **The Sharadar subscription ended on 2026-09-14.** The store on this machine is frozen at
> 2026-09-10 and the DAG that downloaded ① and ② is off. The steps in ① and ② below work **only with
> an active Sharadar subscription**.

| | What | How | How often | Without it |
|---|---|---|---|---|
| **①** | Prices, financials, listings → `~/data/us_micro.duckdb` | `opt-factor ingest` (**the `portfolio-research` repository** — formerly `opt_portfolio`) | Daily while subscribed | The scan ranks on stale prices |
| **②** | ETF prices (`funds.csv.zip`) | An Airflow DAG downloaded it while subscribed (287 MB) | Stopped | ETF proxy validation is empty; the scan stops if `prices` lacks SPY |
| **③** | Physical demand indicators · CPI | `msa data fred-fetch` | **Monthly** | Axis 1 is `data_missing` |
| **④** | Agent evidence | Automatic at screening (web search) | Every run | — |

### ① Sharadar daily increment — daily, with a subscription

```bash
cd ~/git/portfolio-research   # formerly opt_portfolio
uv run opt-factor ingest --store ~/data/us_micro.duckdb \
    --provider sharadar --tables sf1,sep,sfp,daily \
    --since $(date -d '-3 day' +%F)
uv run opt-factor status --store ~/data/us_micro.duckdb
```

Downloading 3 overlapping days catches the vendor's after-the-fact corrections. Needs
`SHARADAR_API_KEY`.

> **The scan now runs even if `prices` has no ETFs (fixed 2026-08-25).**
> Sharadar ships stocks (`SEP`) and funds (`SFP`) in separate files. Depending on how the store is
> built, ETFs may or may not end up in `prices` — and in fact, when a rebuild ran on 2026-08-25,
> **SPY went to 0 rows** and the scan stopped entirely.
>
> SPY is the benchmark for RS and relative turnover, so without it block C is meaningless. The other
> ETFs were already being read from the bulk `funds.csv.zip`, so **there was no reason for SPY alone
> to depend on the store.** `l1/panel._spy_series()` falls back to the bulk file when the store
> lacks it. If both are missing it raises — it does not quietly leave it empty.
>
> **So there is nothing to do on this repository's side.** If you want ETFs in the store, that is a
> decision for the loading side (this repository does not load).
>
> **2026-08-27 — the loading side decided: ETFs do not go into `prices`.** The bulk fallback is not
> a stopgap but **the official path**. The reason is that putting ETF rows into `prices` changes the
> universe of **every** consumer that reads that table — not a change worth making for one
> consumer's convenience. Since the subscription ended, `funds.csv.zip` is no
> longer updated either.
>
> That is why the bulk-fallback log in `Store.close_series` is **INFO**, not WARNING — it is design,
> not an anomaly. When the fallback **fails**, then there is a warning.
>
> If ETFs are ever really needed in `prices`, the agreed direction is a **separate table** (something
> like `etf_prices`) — it adds an official path without touching existing consumers. Not something
> to do now.
>
> The `opt-factor` commands above were copied from `opt_portfolio/docs/factor-system/04-data-contract.md`
> §5 and have not been verified in this repository. On this machine the store is actually built not
> that way but by the Airflow DAG's **bulk rebuild** (`quant-airflow/dags/daily_sharadar.py`), and
> the file has a different owner so the user account cannot write to it. To change the loading path,
> look at that repository.

**What happens when the store falls behind.** The scan ranks on prices as of the snapshot, and
screening looks at **today's web**. That gap is not itself an error — you are just using yesterday's
prices to make today's decision. But if the gap is invisible you cannot trace causes later, so the
thesis records `data_lag_days`, and past 7 days (`DATA_LAG_WARN_DAYS`) research raises a warning.

**After every load, always check `msa data status`** — it shows freshness and row counts together.
If the number of tickers in `prices` **went down**, the load deleted something. Do not stop at
freshness.

**To check the current state**, use `msa data status` — the `end` of `prices` and `fundamentals` is
the last day in the store.

### ② Sharadar bulk CSV — downloaded daily by an Airflow DAG while subscribed

`~/data/sharadar/*.csv.zip` (3.4 GB). `msa` reads `funds.csv.zip` from these directly as daily ETF
prices (`store.etf_prices()`) — the store's `prices` contains no ETFs.

> **The previous version said "by hand with a browser login, once a quarter"; that was not true.**
> quant-airflow's daily DAG downloaded `funds.csv.zip` (287 MB) every day (it is off now that the
> subscription has ended). **Do not delete it — without a subscription it cannot be downloaded
> again.** The scan reads it when `prices` lacks SPY.

So the bulk fallback in `Store.close_series` is not a stopgap but **the official path** (quoted
under §6 above).

### ③ FRED — monthly

```bash
cd ~/git/macro-sector-agent
uv run msa data fred-fetch          # prints the name of every failed series and exits with code 1
```

US monthly statistics come out mid-following-month — **downloading daily gets nothing new.** Once
around the 20th of each month is enough. When a series is discontinued you get a 400 and it shows up
in the failure list. Then change the `physical_ref` in `state/themes.yaml` to a live replacement
symbol (2 were replaced on 2026-08-25 — leave the reason and the limits of the replacement as a
comment right there).

---

## 7. Cadence — what, and how often

```bash
# ── Daily (after market close) ─────────────────────────
# with a Sharadar subscription, run the load in §6 ① first
cd ~/git/macro-sector-agent
uv run msa scan --top 20        # theme ranking
uv run msa check --daily        # only while holding — invalidation and stop checks

# ── Only when looking at a new theme (monthly is enough) ──
uv run msa research <theme> --record state/fixtures
uv run msa picks <theme>

# ── Monthly ────────────────────────────────────────────
uv run msa data fred-fetch

# ── Quarterly ──────────────────────────────────────────
# msa ops calibration · msa ops rejections-update
```

**There is no reason to run screening daily.** Theme cycles move over months, and a thesis that
changes in a day is not a thesis but noise. If you want to look at a verdict again in between,
reproduce it for $0 from the recorded fixtures (§3).

On the other hand, **checking invalidation conditions (`msa check --daily`) is right to do daily.**
A thesis can break overnight regardless of the cycle — that is exactly why the invalidation
conditions were written down in advance.

## 7.4 Evidence audit — runs automatically every day

`msa run daily` takes **only the evidence of eligible themes**, fetches the source documents and
compares them (also runnable alone as `msa ops audit-evidence <theme>`). Ineligible themes are
skipped — there is no reason to fetch dozens of URLs every day for themes you will not buy.

What it checks: whether the numbers written in a `claim` **actually appear in that document**. The
schema checks only form, so if the URL exists and the date is not in the future it passes — while
the claim can still carry figures that are not in the source.

| Status | Meaning |
|---|---|
| `verified` | **Every** number in the claim was found |
| `partial` | One or more were not found — a list is shown. **Open these first** |
| `unreachable` | 403, paywall, timeout. **Means neither right nor wrong** |
| `unsupported` | A format whose body is not read, such as PDF |

**There is no ratio threshold** — it is `verified` only if everything is found. A value like
"70% or more" would be a threshold picked without basis (`CLAUDE.md` §1), and above all **one wrong
number makes a verdict.**

**Unit conversion is handled** (2026-08-26). This was the biggest source of false alarms — the
Korean "순손실 2,220만 달러" (net loss of 22.2 million dollars) appears in the English source as
`$22.2 million`. Now a number with `만`·`억`·`조` attached is searched for both in plain units and in
thousand/million/billion notation. Measured:

Trailing zeros are matched too — a claim's `6.0%` appears in the source as `6 percent`.

| | Before | After |
|---|---|---|
| `partial` | 23 | **9** |
| `verified` | 13 | **27** |

*(`shipping_container` + `managed_care`, the 46 pieces of evidence behind the verdicts)*

**Only the search side is widened.** Candidates with shifted digits are matched **up to number
boundaries** — if the candidate `4` from `400만` matched inside `1,400` or `4.7`, widening the
search would switch the check off. Adding the boundary did catch again 2 items (`[8]` · `[22]`)
that had been passing wrongly.

**The remaining 9 are not notation problems.** They are rounding (`3,500만 명` ↔ `35.4 million`) or
figures that are not in the document — `[17]` attached `$340B` and `120만 명` (1.2 million people),
which are not in it, to a document explaining the provider tax, and `[1]` attached a 2016–2021 time
series to a *2026* enrollment status page. These are what this check was built to catch.

**What this check cannot do: context.** Even if the number is in the document, it may mean something
different from what the claim says. The audit (2026-08-25) found a real case — the source's "109
fewer counties" was written as "225 exits". In the end, the evidence behind the axes that made a
verdict has to be read in the original by a person. This table only tells you **which to open
first**.

## 7.5 What eligible means and does not mean

**`portfolio_eligible: True` means "not a value trap", not "OK to buy now".**

All five axes ask whether the industry is **dying**. There is **no** term in `docs/04` §4 that asks
"is capital coming in now" (= which phase of the cycle it is in). On 2026-08-25 `shipping_container`
slipped through that gap — the thesis body said "the conditions for entering the cycle are not met",
yet it came out eligible at 0.75. It was registered as a design question (`docs/19`); until then the
current behavior is **display only**.

**So when you get an eligible theme, always read the thesis body (`claim` · `mechanism`).**
If you buy on the gate numbers alone, you will read a thesis that says "do not go in" as a buy
signal.

## 7.6 Before you trust the evidence (2026-08-25 audit)

In a sample of 74, **about 20% were defective**: figures not in the source, URLs pointing to the
wrong document, and two-year-old articles relabeled as recent. The verdict formula was correct, but
**the evidence fed into it was weak.**

What the validator now catches: placeholder dates (`YYYY-MM-01`, 70 of 309 measured = 23%) ·
citing one's own input as a source (`internal://`) · future dates · older than 12 months.

**Figures not in the source are caught by `msa ops audit-evidence`** (§7.4, added 2026-08-26) — it
runs automatically every day. But **it still cannot see context.** Before putting money on it, open
any evidence marked `partial` and compare it yourself.

## 8. Never do these

- **Do not buy on the scan rank alone.** A theme that has not been through ② is not a candidate.
- **Do not read the list as a recommendation.** The list means "passed the hard exclusions", not
  "good".
- **Do not rewrite evidence dates.** The validator blocks future dates, but changing the date because
  it was blocked is forgery. Change the evidence.
- **Do not read eligible as a buy signal** (§7.5).
- **Do not trust evidence without checking it** (§7.6) — at least open the sources behind the
  verdict.
- **Do not set weights by search** (`CLAUDE.md` §1). To change the structure, write a
  pre-registration document first (`docs/12` · `14` · `15` · `17` are examples).
