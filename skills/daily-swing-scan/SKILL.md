---
name: daily-swing-scan
description: 채택한 스윙 규칙으로 오늘(또는 최근 몇 세션) 진입 후보를 뽑는다. 주문을 넣지 않는다.
---

# 매일 스윙 스캔

장 마감 후 또는 다음날 아침에, 돌파·눌림 신호를 확인하고 후보만 정리할 때 사용합니다. 이 스킬은 **조회와 선별만** 합니다. 주문을 전송하지 마세요.

## 사전 조건

- 규칙: [wiki/swing-rules.md](../../wiki/swing-rules.md)
- 서킷 브레이커가 켜져 있으면 후보를 적어 두되, 신규 매수 제안은 [서킷 브레이커 스킬](../sleeve-circuit-breaker/SKILL.md)에 따라 보류합니다.
- 시세 캐시가 오래됐으면 먼저 `python code/swing/data_fetch.py`를 실행합니다.

## 절차

1. 저장소 루트에서 `python code/swing/scan_today.py`를 실행합니다. 스크립트는 `code/swing/` 기준으로 데이터를 읽고 `code/swing/results/scan_today_final.json`에 저장합니다.
2. 결과의 `as_of` 날짜가 기대한 마지막 거래일인지 확인합니다.
3. `regime`을 봅니다. `spy_vs_200`, `pct_above_200`은 시장 상태 참고용입니다. 개별 신호 필터를 바꾸지 마세요.
4. `BO`와 `TP` 목록을 읽습니다.
   - `fresh: true` 는 가장 최근 봉에서 신호가 난 후보입니다. 우선순위를 둡니다.
   - 6개월 수익률(`mom6m`)이 이미 정렬 기준입니다. 상위부터 보되, 동시 보유 한도 8종목과 이미 가진 종목을 감안합니다.
5. 각 후보에서 다음을 적습니다. 종가 기준 추정치이며, 실제 진입은 다음 날 시가입니다.
   - 종목, 신호일, 전략(BO/TP)
   - 표시 종가, 손절(`stop`), 손절 비율, +2R(`tp_2R`)
6. `BO_watch`는 아직 돌파 전이지만 50일 고점 3% 안쪽인 종목입니다. 감시 목록으로만 두고, 당일 매수 후보로 올리지 않습니다.
7. 3–4개 정도로 추립니다. 주문을 만들지 말고, 사용자에게 후보와 손절·+2R만 보고합니다.
8. 매수로 이어가려면 [주문 준비 스킬](../position-sizing-and-orders/SKILL.md)로 넘깁니다. 사용자 확인 전에는 주문 파일을 `--confirm`으로 실행하지 않습니다.

## 참고 코드와 문서

- `code/swing/scan_today.py`, `code/swing/engine.py`, `code/swing/data/universe.json`
- 필요하면 `code/swing/scan_stats.py`로 스캐너 빈도를 볼 수 있습니다.
- [wiki/caveats.md](../../wiki/caveats.md)
