# Toss Open API 헬퍼

토스증권 Open API 클라이언트 스크립트입니다. **인증 정보는 저장소에 넣지 않습니다.** 개념 안내는 [wiki/toss-api.md](../../wiki/toss-api.md), 스펙은 [wiki/reference/toss_openapi.json](../../wiki/reference/toss_openapi.json)을 보세요.

## 자격 증명

아래 중 하나를 사용하세요.

1. 환경 변수 `TOSS_CLIENT_ID`, `TOSS_CLIENT_SECRET` (권장)
2. 추적하지 않는 env 파일 경로를 `TOSS_ENV_FILE`에 지정 (형식은 저장소 루트의 `.env.example`과 동일)

계좌 번호는 `TOSS_ACCOUNT_SEQ` 또는 주문 계획 파일의 `account_seq`로만 넘깁니다.

## 스크립트

이 폴더에서 실행하세요.

| 파일 | 역할 |
| --- | --- |
| `readonly_check.py` | 토큰·계좌·보유 조회의 HTTP 상태만 확인 (본문은 출력하지 않음) |
| `fetch_holdings.py` | 보유 종목을 `holdings_raw.json`으로 저장 (gitignore) |
| `fetch_account_state.py` | 보유·매수가능금액 등 조회. `--symbols AAPL,MSFT` 선택 |
| `place_orders.py` | 기본은 드라이런. 실제 주문은 `--confirm`이 있을 때만, 그리고 매번 사용자 확인 후에만 |

```bash
export TOSS_ENV_FILE=/path/to/untracked/toss.env
cd code/toss
python readonly_check.py
python place_orders.py orders.example.json          # dry run
# python place_orders.py my_orders.json --confirm   # 실제 주문. 사용 전 반드시 확인
```

주문 계획 파일, 드라이런/실주문 로그, 계좌 스냅샷은 `.gitignore` 대상입니다. 운영 절차는 [skills/position-sizing-and-orders/SKILL.md](../../skills/position-sizing-and-orders/SKILL.md)를 따릅니다.
