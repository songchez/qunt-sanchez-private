# 토스증권 Open API 안내

원문 개요는 [reference/toss_overview.md](reference/toss_overview.md), 스펙(v1.2.31)은 [reference/toss_openapi.json](reference/toss_openapi.json)입니다. 헬퍼 스크립트는 `code/toss/`에 있습니다.

## 인증

- OAuth 2.0 Client Credentials Grant. `POST /oauth2/token`
- 이후 요청은 `Authorization: Bearer {access_token}` 헤더를 씁니다.
- 계좌·자산, 주문, 조건주문은 추가로 `X-Tossinvest-Account` 헤더가 필요합니다.
- 시세·종목 등 시장 데이터는 토큰만으로 호출할 수 있습니다.

## 이 저장소에서 자격 증명을 다루는 법

- `TOSS_CLIENT_ID`, `TOSS_CLIENT_SECRET` 환경 변수, 또는 `TOSS_ENV_FILE`이 가리키는 **추적하지 않는** env 파일만 사용합니다.
- 형식은 루트의 `.env.example`을 복사하세요. 값이 채워진 파일은 커밋하지 않습니다.
- 계좌 번호는 `TOSS_ACCOUNT_SEQ` 또는 로컬 주문 계획 파일의 `account_seq`로만 넘깁니다.
- 스크립트는 특정 컴퓨터의 시크릿 폴더 경로를 하드코딩하지 않습니다.

## 주문 시 기억할 점

- 미국 지정가/시장가 주문은 `symbol`, `side`, `orderType`, `timeInForce`, 그리고 `quantity` 또는 `orderAmount` 중 하나만 보냅니다.
- `clientOrderId`는 선택, 최대 36자입니다. 10분 안에 같은 ID를 다시 보내면 같은 주문으로 처리됩니다.
- 미국 소수점 매수는 `orderAmount` 시장가만 가능하고, 정규장 중에서도 제한된 시간대(문서 기준 23:30–05:00 KST, 장 마감 1시간 전까지)에만 됩니다.
- 자동 환전은 없습니다. 달러 매수 가능 금액을 먼저 확인하세요.
- 미국 수수료는 스펙에 0.1%로 적혀 있으며, 이벤트 종료일이 있을 수 있으니 호출 시점에 `GET /api/v1/commissions`로 확인하세요.

## 스크립트

`code/toss/place_orders.py`는 기본이 드라이런입니다. `--confirm`이 있을 때만 POST가 나갑니다. 실제 주문 전에는 반드시 사용자 확인을 받습니다. 절차는 [주문 스킬](../skills/position-sizing-and-orders/SKILL.md)입니다.

조회 스크립트가 만드는 `holdings_raw.json`, `account_state.json`, 주문 로그는 `.gitignore` 대상입니다.
