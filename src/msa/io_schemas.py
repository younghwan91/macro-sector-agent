"""JSON 산출물의 타입 있는 모양 (`docs/29-typed-settings.md` §5).

기계가 다시 읽는 JSON 중 **한 번의 dict 리터럴로 만들어지는 것**만 여기 `TypedDict` 로 적는다.
mypy strict 가 생산 지점에서 키 이름·값 타입을 검사한다 — 키 오타나 빠진 키가 CI 에서 걸린다.
파일의 바이트는 바꾸지 않는다(키 순서·값 그대로).

- `RunJson` · `RunStepJson` — `state/runs/<asof>/<cadence>-run.json`
  (`msa.pipeline.run.RunReport.as_dict`)
- `AlertJson` — `state/checks/<date>/alerts.json` 배열의 원소 (`msa.ops.alerts.Alert.to_json`)

일간 다이제스트(`state/daily/<asof>/digest.json`)는 아직 아니다 — 만든 뒤에 키를 더하고
(`digest["judged"]` · `digest["evidence_audit"]`) `dict[str, Any]` 로 여러 렌더러에 넘긴다.
`docs/29` §6 의 후속 항목이다.
"""

from __future__ import annotations

from typing import Any, TypedDict


class RunStepJson(TypedDict):
    """`<cadence>-run.json` 의 `steps[]` 한 줄 (`msa.pipeline.run.StepResult`)."""

    name: str
    status: str
    reason: str
    outputs: list[str]
    seconds: float
    details: dict[str, Any]


class RunJson(TypedDict):
    """`state/runs/<asof>/<cadence>-run.json` — 케이던스 실행 한 번의 단계 장부."""

    cadence: str
    asof: str
    started_at: str
    write: bool
    state_root: str
    params: dict[str, Any]
    stopped: bool
    stopped_reason: str
    exit_code: int
    steps: list[RunStepJson]
    human_todo: list[str]
    notes: list[str]
    out_dir: str | None


class AlertJson(TypedDict):
    """`alerts.json` 배열의 원소 하나 (`msa.ops.alerts.Alert`)."""

    kind: str
    date: str
    theme: str
    ticker: str | None
    facts: dict[str, Any]
    text: str


__all__ = ["AlertJson", "RunJson", "RunStepJson"]
