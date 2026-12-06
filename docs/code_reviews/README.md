# 파일별 코드 리뷰 · 데이터 흐름 명세

`src/msa/` 의 소스 파일마다 하나씩 대응한다(`docs/code_reviews/<원본 경로>.md`). 각 문서는 같은 여섯 절을 갖는다 —
목적과 위치 · 공개 인터페이스(호출자 포함) · 데이터 흐름 · 지키는 규칙(`CLAUDE.md` §N) · 심층 리뷰 · 테스트.

> **지위:** 2026-12-07 `main`(`da73876` 이후)을 서브 에이전트가 **읽기만 해서** 쓴 정적 리뷰다. 코드를 실행하지 않았다.
> 심층 리뷰의 관찰에는 `VERIFIED`(호출 경로를 따라가 확인) / `SUSPECTED`(추정)가 붙어 있다. 관찰은 결론이 아니라
> 후보다 — 고치기 전에 재현하고, 판정 상수의 값은 관찰을 근거로 바꾸지 않는다(`CLAUDE.md` §1).
> 저장소 전체 감사 요약은 [`AUDIT_MASTER.md`](../../AUDIT_MASTER.md), 구조는 [`ARCHITECTURE.md`](../../ARCHITECTURE.md).
> `src/msa/vendor/`(다른 저장소에서 복사한 모듈)와 `__init__.py` 는 대상이 아니다.

| 소스 | 리뷰 |
|---|---|
| `src/msa/basis.py` | [리뷰](src/msa/basis.py.md) |
| `src/msa/cli.py` | [리뷰](src/msa/cli.py.md) |
| `src/msa/coerce.py` | [리뷰](src/msa/coerce.py.md) |
| `src/msa/config.py` | [리뷰](src/msa/config.py.md) |
| `src/msa/console.py` | [리뷰](src/msa/console.py.md) |
| `src/msa/data/edgar.py` | [리뷰](src/msa/data/edgar.py.md) |
| `src/msa/data/fred.py` | [리뷰](src/msa/data/fred.py.md) |
| `src/msa/data/pit.py` | [리뷰](src/msa/data/pit.py.md) |
| `src/msa/data/schema.py` | [리뷰](src/msa/data/schema.py.md) |
| `src/msa/data/store.py` | [리뷰](src/msa/data/store.py.md) |
| `src/msa/data/universe.py` | [리뷰](src/msa/data/universe.py.md) |
| `src/msa/dates.py` | [리뷰](src/msa/dates.py.md) |
| `src/msa/demo.py` | [리뷰](src/msa/demo.py.md) |
| `src/msa/doctor.py` | [리뷰](src/msa/doctor.py.md) |
| `src/msa/errors.py` | [리뷰](src/msa/errors.py.md) |
| `src/msa/fmt.py` | [리뷰](src/msa/fmt.py.md) |
| `src/msa/io.py` | [리뷰](src/msa/io.py.md) |
| `src/msa/l1/backtest.py` | [리뷰](src/msa/l1/backtest.py.md) |
| `src/msa/l1/blocks.py` | [리뷰](src/msa/l1/blocks.py.md) |
| `src/msa/l1/cache.py` | [리뷰](src/msa/l1/cache.py.md) |
| `src/msa/l1/fundamentals.py` | [리뷰](src/msa/l1/fundamentals.py.md) |
| `src/msa/l1/panel.py` | [리뷰](src/msa/l1/panel.py.md) |
| `src/msa/l1/physical.py` | [리뷰](src/msa/l1/physical.py.md) |
| `src/msa/l1/scan.py` | [리뷰](src/msa/l1/scan.py.md) |
| `src/msa/l1/scoreboard.py` | [리뷰](src/msa/l1/scoreboard.py.md) |
| `src/msa/l1/structures.py` | [리뷰](src/msa/l1/structures.py.md) |
| `src/msa/l2/analyst.py` | [리뷰](src/msa/l2/analyst.py.md) |
| `src/msa/l2/regime.py` | [리뷰](src/msa/l2/regime.py.md) |
| `src/msa/l35/analyst.py` | [리뷰](src/msa/l35/analyst.py.md) |
| `src/msa/l35/balance.py` | [리뷰](src/msa/l35/balance.py.md) |
| `src/msa/l3/claude_code.py` | [리뷰](src/msa/l3/claude_code.py.md) |
| `src/msa/l3/contracts.py` | [리뷰](src/msa/l3/contracts.py.md) |
| `src/msa/l3/evidence_audit.py` | [리뷰](src/msa/l3/evidence_audit.py.md) |
| `src/msa/l3/evidence_triage.py` | [리뷰](src/msa/l3/evidence_triage.py.md) |
| `src/msa/l3/gates.py` | [리뷰](src/msa/l3/gates.py.md) |
| `src/msa/l3/pipeline.py` | [리뷰](src/msa/l3/pipeline.py.md) |
| `src/msa/l3/providers.py` | [리뷰](src/msa/l3/providers.py.md) |
| `src/msa/l3/roles.py` | [리뷰](src/msa/l3/roles.py.md) |
| `src/msa/l3/schema.py` | [리뷰](src/msa/l3/schema.py.md) |
| `src/msa/l4/analyst.py` | [리뷰](src/msa/l4/analyst.py.md) |
| `src/msa/l4/axes.py` | [리뷰](src/msa/l4/axes.py.md) |
| `src/msa/l4/backtest.py` | [리뷰](src/msa/l4/backtest.py.md) |
| `src/msa/l4/barbell.py` | [리뷰](src/msa/l4/barbell.py.md) |
| `src/msa/l4/features.py` | [리뷰](src/msa/l4/features.py.md) |
| `src/msa/l4/picks.py` | [리뷰](src/msa/l4/picks.py.md) |
| `src/msa/l4/risk.py` | [리뷰](src/msa/l4/risk.py.md) |
| `src/msa/l4/structures.py` | [리뷰](src/msa/l4/structures.py.md) |
| `src/msa/l5/inputs.py` | [리뷰](src/msa/l5/inputs.py.md) |
| `src/msa/l5/ladders.py` | [리뷰](src/msa/l5/ladders.py.md) |
| `src/msa/l5/optimize.py` | [리뷰](src/msa/l5/optimize.py.md) |
| `src/msa/l5/plan.py` | [리뷰](src/msa/l5/plan.py.md) |
| `src/msa/l5/positions.py` | [리뷰](src/msa/l5/positions.py.md) |
| `src/msa/l5/risk.py` | [리뷰](src/msa/l5/risk.py.md) |
| `src/msa/l5/run.py` | [리뷰](src/msa/l5/run.py.md) |
| `src/msa/ops/alerts.py` | [리뷰](src/msa/ops/alerts.py.md) |
| `src/msa/ops/calibration.py` | [리뷰](src/msa/ops/calibration.py.md) |
| `src/msa/ops/charts.py` | [리뷰](src/msa/ops/charts.py.md) |
| `src/msa/ops/check.py` | [리뷰](src/msa/ops/check.py.md) |
| `src/msa/ops/ingest.py` | [리뷰](src/msa/ops/ingest.py.md) |
| `src/msa/ops/journal.py` | [리뷰](src/msa/ops/journal.py.md) |
| `src/msa/ops/readme_block.py` | [리뷰](src/msa/ops/readme_block.py.md) |
| `src/msa/ops/rejections.py` | [리뷰](src/msa/ops/rejections.py.md) |
| `src/msa/ops/reproduce.py` | [리뷰](src/msa/ops/reproduce.py.md) |
| `src/msa/ops/resolutions.py` | [리뷰](src/msa/ops/resolutions.py.md) |
| `src/msa/ops/scheduler.py` | [리뷰](src/msa/ops/scheduler.py.md) |
| `src/msa/ops/state_files.py` | [리뷰](src/msa/ops/state_files.py.md) |
| `src/msa/ops/thesis.py` | [리뷰](src/msa/ops/thesis.py.md) |
| `src/msa/pipeline/assemble.py` | [리뷰](src/msa/pipeline/assemble.py.md) |
| `src/msa/pipeline/daily.py` | [리뷰](src/msa/pipeline/daily.py.md) |
| `src/msa/pipeline/run.py` | [리뷰](src/msa/pipeline/run.py.md) |
| `src/msa/sector.py` | [리뷰](src/msa/sector.py.md) |
| `src/msa/status.py` | [리뷰](src/msa/status.py.md) |
| `src/msa/themes.py` | [리뷰](src/msa/themes.py.md) |
| `src/msa/thesis.py` | [리뷰](src/msa/thesis.py.md) |
| `src/msa/triage.py` | [리뷰](src/msa/triage.py.md) |
