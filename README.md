# qunt-sanchez-private

미국 주식·ETF를 대상으로 한 개인 퀀트 전략 저장소입니다. 기본은 **장기 적립(코어 80–90%)** 이고, 자산의 **10–20%는 스윙 트레이딩 슬리브**로 운용합니다.

이 저장소는 Private입니다. 토스 API 키, 계좌번호, 실보유 수량·평단·잔고는 절대 커밋하지 마세요.

## 세 구역

| 구역 | 역할 |
| --- | --- |
| [wiki/](wiki/index.md) | 전략 원칙, 규칙, 백테스트 결과, 용어, 토스 API 안내 |
| [skills/](skills/README.md) | 매일 스캔, 주문 준비, 청산, 서킷 브레이커, 백테스트 재실행 절차 |
| [code/](code/README.md) | 스윙·리스크 규칙·토스 헬퍼·연구 스크립트와 결과 파일 |

주문은 항상 사전에 확인합니다. `code/toss/place_orders.py`의 기본값은 드라이런이고, 실제 전송은 `--confirm`이 있을 때만 나갑니다. 절차는 [주문 준비 스킬](skills/position-sizing-and-orders/SKILL.md)을 따릅니다.

## 빠른 시작

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 스윙 데이터와 오늘 스캔 (주문 없음)
python code/swing/data_fetch.py
python code/swing/scan_today.py

# 채택 규칙으로 백테스트를 다시 돌리려면
python code/swing/finalize.py
```

토스 연동은 환경 변수 또는 추적하지 않는 env 파일을 사용합니다. 형식은 `.env.example`, 안내는 [wiki/toss-api.md](wiki/toss-api.md)를 보세요.

채택 규칙의 요지는 [wiki/swing-rules.md](wiki/swing-rules.md), 검증된 성과는 [wiki/backtest-results.md](wiki/backtest-results.md)에 있습니다.
