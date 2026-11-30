---
name: run-backtests
description: 스윙 채택 규칙 또는 코어/위성 리스크 규칙 백테스트를 재실행하고, 결과를 위키 숫자와 비교한다.
---

# 백테스트 실행

규칙을 바꾸기 전후, 또는 데이터를 최신으로 갱신한 뒤 성과를 다시 볼 때 사용합니다. 비교 기준은 [wiki/backtest-results.md](../../wiki/backtest-results.md)입니다.

## 공통

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

스크립트는 `__file__` 기준으로 입출력을 찾습니다. 저장소 루트에서 아래 명령을 실행하면 됩니다.

## 스윙 (채택 전략)

1. `python code/swing/data_fetch.py` — Yahoo에서 OHLCV를 받아 `code/swing/data/*.pkl`을 만듭니다. 이 파일은 gitignore입니다.
2. 빠르게 확인하려면 `python code/swing/quicktest.py`.
3. 채택 규칙의 최종 커브와 지표는 `python code/swing/finalize.py`. 결과는 `code/swing/results/final_results.json` 등으로 덮어씁니다.
4. 전체 그리드는 시간이 오래 걸립니다. `python code/swing/grid.py`.
5. 품질 점수를 다시 매기려면 `EVALUATE_BACKTEST`에 `evaluate_backtest.py` 경로를 넣습니다. 없어도 finalize는 완료됩니다.
6. `MIX.full`의 CAGR, MDD, Sharpe, 2022년 수익률을 위키에 적힌 값과 비교합니다. 데이터가 길어지면 숫자가 달라질 수 있습니다. 위키를 바꿀 때는 파일에서 다시 읽고, 추정치를 넣지 마세요.

## 리스크 규칙

1. `code/risk_rules/holdings.example.json`을 참고해 `holdings.local.json`을 만듭니다. 실보유 파일이면 커밋하지 않습니다.
2. `python code/risk_rules/risk_rules_backtest.py` (또는 `--holdings`로 경로 지정).
3. 집계는 `code/risk_rules/reports/risk_rules_results.csv`, `walkforward.csv`에 나옵니다. `current_exit_flags.csv`는 로컬 전용이며 gitignore입니다. 커밋하지 마세요.

## 연구 아카이브

이전 실험은 `code/research/`에 있습니다. 안내: `code/research/README.md`. 채택 전략을 바꿀 때는 스윙 결과와 [한계](../../wiki/caveats.md)를 함께 보고하세요.
