# 감사·문서·품질 PR 묶음 (2026-12-07 사용자 지시)

**완료 기준:** 아래 8개 PR 이 각각 GitHub CI(check · check-identity · quickstart-windows) 초록으로 머지되고, PR 8 에
우선순위별 이슈(최대 10개) 링크가 실린다. **로컬에서 pytest·린터·인터프리터·빌드를 돌리지 않는다**(사용자 지시 — 같은 머신에서
여러 에이전트가 돈다). 검증은 GitHub CI 가 맡고, push 는 `SKIP_CI_LOCAL=1`(pre-push 훅의 ci-local 만 건너뜀, 신원 검사는 유지).

| # | 브랜치 | 내용 | PR | 상태 |
|---|---|---|---|---|
| 1 | `docs/audit-and-architecture` | `AUDIT_MASTER.md` · `ARCHITECTURE.md` · README 보완 · 이 문서 | #29 | 머지 |
| 2 | `test/static-suite` | 실행하지 않고 작성한 경계값·실패 경로 테스트 (CI 가 돌린다) | #31 | 머지 |
| 3 | `fix/audit-critical-high` | `AUDIT_MASTER.md` 의 Critical·High 만 코드에 반영 | #32 (#30 은 base 브랜치 삭제로 자동 종료) | 머지 |
| 4 | `docs/deep-file-reviews` | 핵심 소스 파일별 `docs/code_reviews/<경로>.md` | #33 | 머지 |
| 5 | `refactor/type-hints-and-docstrings` | 타입 힌트(mypy strict 가 이미 강제) · Google-style docstring · 불필요한 print 정리 | #45 | CI 대기 |
| 6 | `ci/workflows-and-quality-gates` | CI·pre-commit·린터 설정 | #28 | 머지 (macOS 잡은 첫 CI 실패로 빼고 ROADMAP 에 남김) |
| 7 | `refactor/typed-configs-and-schemas` | 환경 변수·입출력 스키마를 타입 있는 설정으로 | #44 | CI 대기 |
| 8 | `docs/roadmap-and-issues` | `ROADMAP.md` · 이슈 | 이 PR — 이슈 #34–#43 | CI 대기 |

지키는 저장소 규칙: 판정 상수의 **값**은 바꾸지 않는다(`CLAUDE.md` §1 — 위치를 옮기면 `msa.basis` 레지스트리도 같이 옮긴다),
`journal/` 은 손대지 않는다(§6), README 의 `<!-- MSA:LATEST -->` 블록은 손대지 않는다, 성과 수치를 쓰지 않는다(§7).
