# src/msa/l1/cache.py

L1 의 세 캐시(패널·재무·지표)가 쓰는 parquet·JSON 파일 이름을 한 곳에 모은 얇은 모듈이다.
파일 이름 규칙은 `state/cache/l1_<종류>_<지문>.{parquet,json}` 이고, 지문은 `panel._fingerprint` 가 만든다.
파이프라인에서 L0(스토어)와 L1 계산 사이의 캐시 계층이며, 계산 로직은 없다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `FingerprintCache` | `@dataclass(frozen) (cache_dir: Path, fingerprint: str)` | — | — | `l1/panel.py`, `l1/scan.py` |
| `FingerprintCache.at` | `at(fingerprint, cache_dir=None)` | `FingerprintCache` | `OSError`(mkdir) | `l1/panel.py`(`save`·`load_cached_panel`·`build_panel`), `l1/scan.py`(`prepare_inputs`) |
| `.panel` · `.spy` · `.panel_meta` | property | `Path` | — | `l1/panel.py` |
| `.fund` · `.fund_ss` · `.fund_actions` · `.fund_meta` | property | `Path` | — | `l1/scan.py`(`load_or_build_fund`) |
| `.indicators` · `.indicators_meta` | property | `Path` | — | `l1/scan.py`(`load_or_build_indicators`) |
| `.has(*files)` | 파일 전부 존재 여부 | `bool` | — | `l1/panel.py`, `l1/scan.py` |
| `.read_meta(path)` (static) | JSON 읽기 | `dict` | `FileNotFoundError`, `JSONDecodeError` | `l1/panel.py`, `l1/scan.py` |
| `.write_meta(path, meta)` (static) | `msa.io.dump_json` 위임 | `None` | IO 오류 | `l1/panel.py`, `l1/scan.py` |
| `.read_frame(path)` (static) | `pd.read_parquet` | `DataFrame` | IO·parquet 오류 | `l1/panel.py`, `l1/scan.py` |
| `newest_fingerprint` | `(cache_dir, stem="panel")` | `str \| None` | — | `l1/panel.py`(`load_cached_panel`, 지문 미지정 시) |

## 데이터 흐름

- 입력: `msa.config.paths().cache`(= `$MSA_STATE/cache`, 기본 `<repo>/state/cache`). DuckDB·네트워크 접근은 없다.
- 변환: 지문 문자열 → 파일 경로 조립. `at()` 은 디렉터리를 만든다(읽기 경로에서도 `mkdir` 부작용이 있다).
- 출력: 경로 객체. 실제 읽기·쓰기는 호출자가 이 객체의 정적 메서드로 한다.
- PIT: 이 모듈은 데이터를 해석하지 않으므로 PIT 판단이 없다. 캐시 유효성(어떤 코드·데이터로 만든 캐시인가)은
  전적으로 지문에 달려 있고, 지문 구성은 `panel._fingerprint` 가 정한다(구성원 배정 + 스토어 최종일 + 위생
  상수 + 집계 SQL·`msa.l1.blocks` 소스 해시).

## 불변식·규칙

- 직접 집행하는 `CLAUDE.md` 규칙은 없다. 간접적으로 §2(조용한 절단 금지)에 기여한다 — 세 캐시가 같은 지문
  접미어를 공유하므로 SQL 이 바뀌면 세 캐시가 함께 무효화된다는 것이 `panel._panel_code_version` 의 전제다.
- 이름 규칙(`l1_<stem>_<fp>`)은 "바꾸지 않았다" 고 머리말이 선언한다. 다른 계층(`l5/risk.py` 주석)이 이 이름을
  직접 안다.

## 심층 리뷰

1. **위험 · VERIFIED** — `newest_fingerprint`: `cache_dir.glob(f"l1_{stem}_*.parquet")` 는 접두어 일치라서
   `stem="fund"` 로 부르면 `l1_fund_ss_<fp>.parquet`·`l1_fund_actions_<fp>.parquet` 도 잡히고,
   `cands[-1].stem.removeprefix("l1_fund_")` 가 `ss_<fp>` 같은 잘못된 지문을 돌려준다. 현재 호출자는 기본값
   `"panel"` 하나뿐이라(`l1_panel_*` 와 겹치는 다른 stem 이 없다) 잠재 결함이다. 지문 길이(16)를 정규식으로
   고정하면 막힌다.
2. **위험 · VERIFIED** — `newest_fingerprint` 는 "수정시각이 가장 최근" 이 기준이다
   (`key=lambda p: p.stat().st_mtime`). 테마 배정이 다른 실행(예: `themes_path` 를 바꾼 스캔)이나 테스트가
   같은 디렉터리에 남긴 패널이 가장 최근이면 `load_cached_panel()` 은 그것을 읽는다. 호출자
   `ops/rejections.py` 는 지문을 넘기지 않는다. 스토어가 2026-09-10 에서 멈춘 지금은 새 패널이 거의 생기지 않아
   실제 위험은 낮다.
3. **개선 · VERIFIED** — `at()` 이 `cdir.mkdir(parents=True, exist_ok=True)` 를 무조건 실행한다. 읽기 전용
   경로(`load_cached_panel`)에서도 디렉터리가 생긴다. 해롭지는 않지만 "캐시가 없다" 를 판단하기 전에
   빈 디렉터리를 만드는 부작용이다.
4. **좋은 점 · VERIFIED** — 세 계층의 파일 이름이 한 곳에 있어 `panel.py`·`scan.py` 가 경로 문자열을 따로
   조립하지 않는다. `has(*files)` 로 "셋 다 있어야 유효" 를 표현해 부분 캐시를 읽지 않는다.

## 테스트

- 직접 테스트 파일은 없다. `tests/test_l1_pipeline.py::test_panel_cache_roundtrip` 이 `load_cached_panel` 경유로
  `newest_fingerprint`(mtime 순서)와 불완전 캐시 거부를 간접 확인한다.
- 공백: `stem` 이 다른 값일 때의 접두어 충돌, 지문 형식 검증은 테스트가 없다.
