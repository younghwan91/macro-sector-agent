# 수동 갱신 실물 시계열

`state/themes.yaml` 에서 `physical_ref.source: manual` 인 테마의 실물 지표를 L1 스캔(축 1)이 여기서 읽는다
(`msa.l1.physical.load_manual_series`). 파일이 없으면 그 테마의 축 1 은 `data_missing` 으로 남는다.

- 파일 이름은 `<SYMBOL>.csv` — `SYMBOL` 은 그 테마의 `physical_ref` 심볼이다 (예: `UXC_SPOT.csv`).
- 열은 `date,value`. 날짜는 월말로 맞춰진다.
- CSV 는 커밋해도 된다. 출처는 커밋 메시지에 남긴다.
