# claude-trading-skills에서 가져올 만한 구체적 전략

- 조사 시점: 2026-11-30 07:13 KST (`Asia/Seoul`, UTC+9)
- 대상 저장소: `tradermonty/claude-trading-skills`
- 범위: 스킬 74개의 `SKILL.md`와 `references/`·스크립트 문서를 읽고, **매매 규칙이 적힌 전략만** 추출했습니다. 규칙을 지어내지 않았고, 이 작업에서는 백테스트를 돌리지 않았습니다. 동시에 돌아가던 `spy_200*` 파일은 수정하지 않았습니다.
- 정렬 기준: (1) 자금 전체 관리(포지션 사이징, 거래당 위험, 최대 노출, 포트폴리오 히트)와 **명시적 손절**, (2) **중기 스윙(수 주~수개월)** 또는 **장기 적립(분할 매수)** 선호, 단기·데이 셋업은 후순위, (3) 먼저 돌려볼 것은 **무료 가격 데이터로 정직하게 재현 가능한지**.

스킬 대부분은 종목 스크리너·분석 절차·검증 방법론입니다. 완성된 '전략'은 생각보다 적고, 완성도에 가까운 것은 보통 **진입 스킬 + 자금관리 스킬**을 붙여야 합니다.

## 먼저 백테스트할 5개 (추천 순)

### 1. IBD distribution-day risk classes with QQQ/TQQQ exposure and trailing-stop caps

- **스킬:** `ibd-distribution-day-monitor` (+ `ftd-detector, position-sizer, drawdown-circuit-breaker`)
- **근거 파일:** `skills/ibd-distribution-day-monitor/SKILL.md`, `skills/ibd-distribution-day-monitor/references/ibd_distribution_methodology.md`, `skills/ibd-distribution-day-monitor/references/tqqq_exposure_policy.md`, `skills/ftd-detector/references/ftd_methodology.md`, `skills/ftd-detector/references/post_ftd_guide.md`
- **보유 기간:** medium-term swing / regime (25-session DD window; exposure held weeks to months)
- **자금 관리:** Whole-portfolio target exposure by risk class, faster cuts on TQQQ than QQQ because of 3x daily compounding. Share sizing is out of scope; hand off to position-sizer. Natural combination: apply TQQQ/QQQ policy for the book, use FTD/status only as a re-entry/regime label, and run drawdown-circuit-breaker on realized P&L.
- **손절:** Policy trailing-stop caps (tighter of user base_trailing_stop_pct and the cap above). No hard initial stop price is defined beyond that cap.
- **무료 데이터 백테스트:** yes, if FMP is replaced with yfinance (or another free daily OHLCV source) for QQQ/SPY/TQQQ
- **ETF vs 개별 주식:** ETF (QQQ/SPY timing; TQQQ/QQQ/cash book)
- **매매 횟수(>=30 기준):** Allocation changes: likely >= 30 over 2010-2026 (clusters several times a year). Full 100%-to-cash round trips may be fewer — confirm in the backtest against backtest-expert's >= 30 trades rule.
- **추천 이유:** Most complete free-data, whole-portfolio money-management system in the pack for a medium-term US ETF book: explicit exposure targets, trailing-stop caps, and mechanical volume/price rules.
- **주의:** Thresholds for the SEVERE MA filter and TQQQ bands are the skill's heuristics, not official IBD order instructions; the skill never executes orders. TQQQ starts 2010-02-11 (path-dependent leverage). Do not mix index and ETF volume series. Combine with FTD carefully: FTD does not publish exposure percentages.

### 2. Cointegration pair trade (z-score mean reversion, market-neutral)

- **스킬:** `pair-trade-screener` (+ `position-sizer, drawdown-circuit-breaker`)
- **근거 파일:** `skills/pair-trade-screener/SKILL.md`, `skills/pair-trade-screener/references/trade_rules_and_reporting.md`, `skills/pair-trade-screener/references/methodology.md`
- **보유 기간:** medium-term swing (half-life must be < 60 days; hard time stop 90 days)
- **자금 관리:** Share-hedged sizing from price-level OLS beta: n_A = gross / (Price_A + beta x Price_B), n_B = beta x n_A. 10-20% of portfolio gross per pair; maximum 5-8 active pairs; avoid highly correlated pairs. Maximum loss per pair 2-3% of total portfolio; sum of pair risks <= 10%.
- **손절:** Exit if z-score extends beyond +/-3.0, or -5% loss on the spread; also a 90-day time-based exit.
- **무료 데이터 백테스트:** yes, with a fixed, predeclared universe and yfinance (do not use FMP screener walk-forward without a point-in-time membership file)
- **ETF vs 개별 주식:** either (skill is written for sector stocks; ETF pairs are the cleaner free-data path)
- **매매 횟수(>=30 기준):** Should exceed 30 over ~10 years with several pairs and the conservative |z| >= 2.0 rule (more at 1.5).
- **추천 이유:** Explicit market-neutral portfolio limits, hard stops, and a weeks-to-months holding period; mechanics are price-only and therefore free-data friendly once the universe is fixed.
- **주의:** Cointegration must be estimated without look-ahead (rolling walk-forward). Stock-pair universes have survivorship/delisting bias unless a point-in-time list is used; ETF pairs (e.g. same-sector funds) reduce that bias. Short-leg borrow costs are not in the skill rules.

### 3. Minervini VCP breakout with worst-case risk, heat, and 2R targets

- **스킬:** `vcp-screener` (+ `breakout-trade-planner, position-sizer, drawdown-circuit-breaker`)
- **근거 파일:** `skills/vcp-screener/SKILL.md`, `skills/vcp-screener/references/vcp_methodology.md`, `skills/vcp-screener/references/scoring_system.md`, `skills/breakout-trade-planner/SKILL.md`, `skills/breakout-trade-planner/references/minervini_entry_rules.md`
- **보유 기간:** medium-term swing (base lasts weeks to many months; trade is held for a 2R target, typically weeks to months, not a day trade). Planner also has an optional 5-minute confirmation mode — treat that as execution microstructure, not the holding period.
- **자금 관리:** Planner defaults: --risk-pct 0.5 (account risk per trade), --max-position-pct 10, --max-sector-pct 30, --max-portfolio-heat-pct 6.0, rating multipliers as above. Methodology text also says risk from entry to stop should be 5-8% (price distance, not account risk) and textbook 1.5-2x normal size (skills/vcp-screener/references/vcp_methodology.md). Use planner numbers when they differ; do not silently mix the two size tables.
- **손절:** Primary: last contraction low minus a 1% buffer (planner default). Methodology: place stop 1-2% below the last contraction low. Reject if risk from worst_entry to stop > 8%. Target 2R.
- **무료 데이터 백테스트:** yes for a fixed universe with yfinance prices/volume; not one-click with the skill's FMP screener
- **ETF vs 개별 주식:** single-stock (S&P 500 names); not an ETF rotation rule
- **매매 횟수(>=30 기준):** Across a large-cap universe over 10+ years, valid breakouts should be able to exceed 30; a single-ticker study will not.
- **추천 이유:** Best trade-level money-management block in the pack (0.5% risk, 6% heat, sector/position caps, 2R, hard stop). Fits medium-term swing. First backtest needs a point-in-time or fixed universe and daily (not 5-minute) fills.
- **주의:** Current S&P 500 membership is a survivorship-biased universe — use point-in-time constituents if possible. VCP detection has many parameters (trend-min-score, wide-and-loose 15%, SMA200 extension 50%, etc.). 5-minute confirmation is short-term microstructure and should be skipped or simplified (daily close above pivot) for a first swing backtest. Never-chase 2% vs 5% language differs between planner and scoring doc — pick one and freeze it.

### 4. S&P 500 200-day breadth exposure zones plus 8MA/200MA timing signals

- **스킬:** `market-breadth-analyzer` (+ `breadth-chart-analyst, exposure-coach, position-sizer, ibd-distribution-day-monitor`)
- **근거 파일:** `skills/market-breadth-analyzer/SKILL.md`, `skills/market-breadth-analyzer/references/breadth_analysis_methodology.md`, `skills/breadth-chart-analyst/SKILL.md`, `skills/breadth-chart-analyst/references/breadth_chart_methodology.md`
- **보유 기간:** Strategic 200MA-breadth signals are medium to long term; 8MA troughs and uptrend-ratio color changes are shorter (tactical, days to weeks). Prefer the strategic/exposure-zone layer for a medium/long preference; treat the tactical color-change layer as optional and secondary.
- **자금 관리:** Whole-portfolio equity exposure bands 90-100 / 75-90 / 60-75 / 40-60 / 25-40 by zone. Binary 8MA/200MA timing is a simpler risk-on/risk-off overlay; prefer the zone map if the goal is portfolio management. Can be combined with exposure-coach ceilings (tighter of the two).
- **손절:** Zone table only says 'wide stops' vs 'tighter stops' — no price formula. Combine with position-sizer ATR stops or the IBD trailing-stop caps if a hard stop is required. The chart-analyst SELL / color-change rules are exit signals, not stops.
- **무료 데이터 백테스트:** yes, on the public breadth CSVs plus a free ETF price series, starting 2016
- **ETF vs 개별 주식:** ETF overlay (typically SPY/QQQ)
- **매매 횟수(>=30 기준):** Binary 200MA-peak sells: possibly well under 30 since 2016. Zone-based exposure changes: more numerous; still verify count in the backtest.
- **추천 이유:** Free data, portfolio-level exposure bands, and a medium/long strategic horizon. Native stop rule is weak, so pair it with ATR or IBD trailing caps. Watch the sample-size/trade-count issue if someone codes only the rare 200MA peaks.
- **주의:** CSV start (~2016) is a short sample for rare 200MA-peak exits — those alone may fail the >= 30 trade rule. Implement the 5-zone exposure map (more frequent adjustments) rather than only peak/trough binary trades. Do not rely on the deprecated OpenCV chart-image path. Uptrend-ratio color changes are more tactical than the preferred horizon — deprioritize that layer.

### 5. Kanchi dividend SOP (40/30/30 accumulation) plus dividend-growth RSI pullback entries

- **스킬:** `kanchi-dividend-sop` (+ `dividend-growth-pullback-screener, value-dividend-screener, position-sizer, portfolio-manager`)
- **근거 파일:** `skills/kanchi-dividend-sop/SKILL.md`, `skills/kanchi-dividend-sop/references/default-thresholds.md`, `skills/dividend-growth-pullback-screener/SKILL.md`, `skills/dividend-growth-pullback-screener/references/rsi_oversold_strategy.md`, `skills/value-dividend-screener/references/screening_methodology.md`
- **보유 기간:** long-term accumulation (Kanchi tranches; RSI recovery 2-12 weeks is only the entry window; documented hold 5-10 years if the thesis is intact)
- **자금 관리:** Kanchi portfolio defaults: 15-30 positions; max single position at cost <= 8%; max sector <= 25%; high-yield bucket (REIT/telecom/utilities combined) <= 35%. Tranche 40/30/30 (or <= 20% tracking if blocked). RSI path: 50/50 scale-in at extreme oversold. Combine with position-sizer (1% risk) only where a stop is also used; do not also size a Kanchi 8% slot at 1% risk without reconciling the two budgets.
- **손절:** Dividend-growth RSI doc: RSI <= 25 -> wait and use a wide 8-10% stop; RSI 26-30 -> 5-8%; RSI 31-35 -> 5%; RSI 36-40 -> tight 3-5% below entry. Exit immediately on stop, or on fundamental deterioration (dividend growth slowing, payout approaching 100%, revenue/EPS turning negative) regardless of RSI. Kanchi SOP emphasizes invalidation via thesis/structural-event blockers more than a % price stop; value-dividend 'when to sell' is fundamental (cut, payout > 100%, P/E > 30 example), not a tight daily stop.
- **무료 데이터 백테스트:** no — not honestly, without a fundamental/dividend history database; do this after the free-data shortlist, or later if a fundamental source is added
- **ETF vs 개별 주식:** single-stock (optional REIT/BDC/ETF in Kanchi's satellite bucket)
- **매매 횟수(>=30 기준):** Entries can exceed 30 over 10-15 years in a broad quality universe; a 15-30 name long-term book will have fewer exits. If holds last years, the >= 30 round-trip rule may fail unless the backtest counts tranche adds and RSI re-entries.
- **추천 이유:** Best long-term accumulation system in the pack (tranches, position/sector caps, explicit pullback stops). Matches a gradual-buying preference, but it needs fundamentals, so it should be queued after the free-data ETF/pair/VCP tests.
- **주의:** Survivorship bias is severe if today's aristocrats are screened backward. The skill's 'Backtesting Results (2010-2020)' in rsi_oversold_strategy.md uses only MSFT/V/MA/AAPL and claims 100% 5-year wins — that is a cherry-picked, survivor sample, not a pack-verified backtest; do not treat it as evidence. Issue #769 currently withholds mechanical buy targets in the CLI.

### 왜 이 순서인가

1. **IBD 분배일 + QQQ/TQQQ 노출 정책**이 자금 전체 관리·손절 캡·중기 보유·ETF·규칙의 기계적 명확함이 가장 잘 맞습니다. 스킬 구현은 FMP를 쓰지만, 규칙 자체는 일봉 OHLCV만 필요해서 백테스트는 yfinance로 바꿔 쓸 수 있습니다. `ftd-detector`는 재진입/국면 라벨로만 쓰고, 노출 비율은 FTD 문서가 'Not assessed'라고 한 만큼 지어내지 않습니다.
2. **페어 트레이드**는 페어당 한도, 포트폴리오 위험 <=10%, z=±3 / 스프레드 -5% / 90일 시간 손절이 모두 명시되어 있고, 보유 기간이 수 주~수개월입니다. 유니버스만 미리 고정하면 가격만으로 돌아갑니다. 개별 주식보다 섹터 ETF 페어가 생존 편향이 적습니다.
3. **VCP + 돌파 플래너**는 팩에서 거래 단위 자금 관리가 가장 탄탄합니다(기본 계좌 위험 0.5%, 히트 6%, 종목 10%, 섹터 30%, 2R, 수축 저점 아래 1% 손절). 중기 스윙입니다. 다만 유니버스·생존 편향·FMP 기본 구현 때문에 3위입니다.
4. **브레드스 노출 구간**은 무료 CSV(2016~)와 포트폴리오 노출 밴드를 줍니다. 다만 스킬 안의 손절은 '넓게/타이트하게' 수준이라 ATR이나 IBD 트레일링 캡을 붙이는 편이 낫고, 200일 브레드스 고점 매도만 쓰면 매매가 30회에 못 미칠 수 있습니다.
5. **칸치 배당 SOP + 배당성장 RSI 눌림**은 장기 적립(40/30/30, 종목 <=8%, 섹터 <=25%)과 명시적 3-10% 손절 밴드가 있어 장기 적립 취향에는 가장 가깝지만, 펀더멘털/배당 데이터가 필요해서 **무료 데이터 1차 테스트 다음**으로 둡니다. 스킬에 적힌 2010-2020 '백테스트'는 MSFT/V/MA/AAPL만 쓴 표본이라 증거로 쓰지 않습니다.

함께 붙일 자금관리 부품: `position-sizer`(기본 거래당 위험 1%, 히트 6-8%), `drawdown-circuit-breaker`(일 -2% / 주 -5% / 월 -8%면 신규 매매 정지), `exposure-coach`(국면별 노출 천장), `portfolio-manager`(전략 배분·5%p 리밸런스).

후순위(단기): Stockbee 모멘텀 버스트(3-5일), 소진 해머(장 마감 직전), 에피소딕 피벗(데이1 촉매), 파라볼릭 숏(인트라데이). 규칙은 있지만 선호 호라이즌과 맞지 않습니다.

## 전체 표

아래 표의 규칙 요약은 스킬 문서에서 가져온 것입니다. 경로를 인용했고, 문서에 없는 숫자는 넣지 않았습니다.

| 순위 | 전략 | 스킬 | 호라이즌 | 자금 관리 | 손절 | 규칙 명확성 | 데이터 | 무료 백테스트 | 매매 횟수 vs >=30 | ETF/주식 |
|---:|---|---|---|---|---|---|---|---|---|---|
| 1 | IBD distribution-day risk classes with QQQ/TQQQ exposure and trailing-stop caps | ibd-distribution-day-monitor | medium-term swing / regime (25-session DD window; exposure held weeks to months) | Whole-portfolio target exposure by risk class, faster cuts on TQQQ than QQQ because of 3x daily compounding. Share sizing is out of scope; hand off to position-sizer. Natural combination: apply TQQQ/QQQ policy for the book, use FTD/status only as a re-entry/regime label, and run drawdown-circuit-breaker on realized P&L. | Policy trailing-stop caps (tighter of user base_trailing_stop_pct and the cap above). No hard initial stop price is defined beyond that cap. | True | Skill implementation requires FMP OHLCV (inventory: paid/limited free tier). Rules themselves use only daily OHLCV for QQQ/SPY (and TQQQ if trading it). Free yfinance can substitute for a backtest. Caveat: skill notes QQQ history can be plan-gated on free FMP; QQQ is an ETF proxy, not ^IXIC; SPY is not ^GSPC. | yes, if FMP is replaced with yfinance (or another free daily OHLCV source) for QQQ/SPY/TQQQ | Allocation changes: likely >= 30 over 2010-2026 (clusters several times a year). Full 100%-to-cash round trips may be fewer — confirm in the backtest against backtest-expert's >= 30 trades rule. | ETF (QQQ/SPY timing; TQQQ/QQQ/cash book) |
| 2 | Cointegration pair trade (z-score mean reversion, market-neutral) | pair-trade-screener | medium-term swing (half-life must be < 60 days; hard time stop 90 days) | Share-hedged sizing from price-level OLS beta: n_A = gross / (Price_A + beta x Price_B), n_B = beta x n_A. 10-20% of portfolio gross per pair; maximum 5-8 active pairs; avoid highly correlated pairs. Maximum loss per pair 2-3% of total portfolio; sum of pair risks <= 10%. | Exit if z-score extends beyond +/-3.0, or -5% loss on the spread; also a 90-day time-based exit. | True | Skill requires FMP company-screener + historical prices. The trading rules are price-only once a universe is fixed. A free-data backtest can use yfinance on a predeclared universe (sector stocks or sector/industry ETF pairs). | yes, with a fixed, predeclared universe and yfinance (do not use FMP screener walk-forward without a point-in-time membership file) | Should exceed 30 over ~10 years with several pairs and the conservative \|z\| >= 2.0 rule (more at 1.5). | either (skill is written for sector stocks; ETF pairs are the cleaner free-data path) |
| 3 | Minervini VCP breakout with worst-case risk, heat, and 2R targets | vcp-screener | medium-term swing (base lasts weeks to many months; trade is held for a 2R target, typically weeks to months, not a day trade). Planner also has an optional 5-minute confirmation mode — treat that as execution microstructure, not the holding period. | Planner defaults: --risk-pct 0.5 (account risk per trade), --max-position-pct 10, --max-sector-pct 30, --max-portfolio-heat-pct 6.0, rating multipliers as above. Methodology text also says risk from entry to stop should be 5-8% (price distance, not account risk) and textbook 1.5-2x normal size (skills/vcp-screener/references/vcp_methodology.md). Use planner numbers when they differ; do not silently mix the two size tables. | Primary: last contraction low minus a 1% buffer (planner default). Methodology: place stop 1-2% below the last contraction low. Reject if risk from worst_entry to stop > 8%. Target 2R. | True | Skill implementation uses FMP (inventory: paid/limited free tier), default S&P 500-style universe. Pattern, trend template, and volume rules are price/volume only (RS needs a benchmark such as SPY/^GSPC). A free-data backtest can use yfinance if the universe is supplied. | yes for a fixed universe with yfinance prices/volume; not one-click with the skill's FMP screener | Across a large-cap universe over 10+ years, valid breakouts should be able to exceed 30; a single-ticker study will not. | single-stock (S&P 500 names); not an ETF rotation rule |
| 4 | S&P 500 200-day breadth exposure zones plus 8MA/200MA timing signals | market-breadth-analyzer | Strategic 200MA-breadth signals are medium to long term; 8MA troughs and uptrend-ratio color changes are shorter (tactical, days to weeks). Prefer the strategic/exposure-zone layer for a medium/long preference; treat the tactical color-change layer as optional and secondary. | Whole-portfolio equity exposure bands 90-100 / 75-90 / 60-75 / 40-60 / 25-40 by zone. Binary 8MA/200MA timing is a simpler risk-on/risk-off overlay; prefer the zone map if the goal is portfolio management. Can be combined with exposure-coach ceilings (tighter of the two). | Zone table only says 'wide stops' vs 'tighter stops' — no price formula. Combine with position-sizer ATR stops or the IBD trailing-stop caps if a hard stop is required. The chart-analyst SELL / color-change rules are exit signals, not stops. | Exposure zones and the listed BUY/SELL triggers are explicit. '8MA reverses from a trough' still needs a mechanical trough definition in code (the scripts detect values; freeze the rule before backtesting). | Free public CSVs: tradermonty.github.io/market-breadth-analysis/market_breadth_data.csv and uptrend-dashboard CSVs. No API key. History cited as 2016-present. Apply the exposure to SPY or QQQ via yfinance. | yes, on the public breadth CSVs plus a free ETF price series, starting 2016 | Binary 200MA-peak sells: possibly well under 30 since 2016. Zone-based exposure changes: more numerous; still verify count in the backtest. | ETF overlay (typically SPY/QQQ) |
| 5 | Kanchi dividend SOP (40/30/30 accumulation) plus dividend-growth RSI pullback entries | kanchi-dividend-sop | long-term accumulation (Kanchi tranches; RSI recovery 2-12 weeks is only the entry window; documented hold 5-10 years if the thesis is intact) | Kanchi portfolio defaults: 15-30 positions; max single position at cost <= 8%; max sector <= 25%; high-yield bucket (REIT/telecom/utilities combined) <= 35%. Tranche 40/30/30 (or <= 20% tracking if blocked). RSI path: 50/50 scale-in at extreme oversold. Combine with position-sizer (1% risk) only where a stop is also used; do not also size a Kanchi 8% slot at 1% risk without reconciling the two budgets. | Dividend-growth RSI doc: RSI <= 25 -> wait and use a wide 8-10% stop; RSI 26-30 -> 5-8%; RSI 31-35 -> 5%; RSI 36-40 -> tight 3-5% below entry. Exit immediately on stop, or on fundamental deterioration (dividend growth slowing, payout approaching 100%, revenue/EPS turning negative) regardless of RSI. Kanchi SOP emphasizes invalidation via thesis/structural-event blockers more than a % price stop; value-dividend 'when to sell' is fundamental (cut, payout > 100%, P/E > 30 example), not a tight daily stop. | Screens, floors, tranches, and RSI stop bands are explicit. Some Kanchi safety/event steps and the current withheld 5y-average target require research or are blocked in the live CLI — a backtest must freeze a simplified, fully numeric subset and say so. | FMP (and optional Finviz Elite for the screeners). Point-in-time fundamentals, regular dividends, and yields — not yfinance prices alone. Inventory marks these skills as paid/limited free tier. | no — not honestly, without a fundamental/dividend history database; do this after the free-data shortlist, or later if a fundamental source is added | Entries can exceed 30 over 10-15 years in a broad quality universe; a 15-30 name long-term book will have fewer exits. If holds last years, the >= 30 round-trip rule may fail unless the backtest counts tranche adds and RSI re-entries. | single-stock (optional REIT/BDC/ETF in Kanchi's satellite bucket) |
| — | PEAD weekly red-candle breakout | pead-screener | medium-term swing (weeks; 5-week monitor, about 4-week time stop) | Risk 1-2% of portfolio per trade; position = (portfolio x risk%) / (entry - stop). Never larger than 1% of ADV20. Maximum 3-5 PEAD positions at once; diversify sectors; reduce size if several are open. | Hard stop below the red candle low. Primary target 2R. Optional: after 1R move stop to breakeven; after 1.5R trail 1R below price. Time exit: consider closing if the target is not reached within 4 weeks of entry (drift weakens after 6-8 weeks post-earnings). | True | Earnings dates + gap vs prior close + weekly OHLCV + ADV. Skill uses FMP. Earnings calendar is the blocker for a prices-only backtest. | partial — prices are free; a historical earnings calendar is not in yfinance reliably | Should exceed 30 over ~10 years if the universe is broad (many names x 4 quarters). | single-stock |
| — | CANSLIM 7-component screen with score-based position bands | canslim-screener | medium-term growth swing (weeks to months), if combined with a pivot entry; the screener itself has no hold period | Score-based position weights of 15-20% / 10-15% / 5-10%. These are much more aggressive than position-sizer (1% risk, 10% max position) and Kanchi (<= 8% at cost). Do not use 15-20% slots without reconciling with the 1% risk / 6-8% heat rules. | Not specified in the screener scoring docs (CANSLIM tradition is often a tight 7-8% stop, but that number is not cited here and must not be invented). | Scoring is explicit; entry/exit/stop are not a complete mechanical strategy in this skill alone. | FMP (earnings, financials, institutional, prices, VIX) plus optional Finviz institutional fallback. Free tier about 35 names/run. | no (fundamentals + institutional sponsorship) | Depends on universe and how often the screen is refreshed; unknown until exits are defined. | single-stock |
| — | Value-dividend quality screen (hold for income, fundamental sells) | value-dividend-screener | long-term accumulation | Diversify; do not concentrate in the top 5; spread across top 20; monitor sector exposure. No per-trade risk % or heat cap in this skill (use Kanchi or portfolio-manager caps). | No price stop. Fundamental/valuation exits only (cut, payout > 100%, P/E > 30 example). | Entry filters yes; position sizing incomplete; some sell rules are qualitative ('debt spike', 'multiple quarters'). | FMP required; Finviz Elite recommended for pre-filter. Stock-screener endpoint not on FMP free plan (as of 2026-11, per SKILL.md). | no | Low turnover; may struggle to reach 30 exits over a decade. | single-stock |
| — | Bubble-O-Meter phase matrix (risk budget, ATR trailing stop, stair-step profits) | us-market-bubble-detector | medium to long (regime overlay on an existing book) | Whole-portfolio risk budget 100 / 70-80 / 50-70 / 40-50 / 20-30% and reduced or halted new entries by phase. | Phase-scaled ATR trailing stop (2.0 / 1.8 / 1.6 / 1.5 / 1.2 x 20-day ATR) plus optional stair-step profit taking. | The matrix and ATR formula are explicit; qualitative +1s and some inputs (IPO, margin debt, P/C) need carefully dated sources. | Inventory: free / no API key (yfinance/Yahoo ok) for VIX and index prices. Full score also needs CBOE Put/Call, FINRA margin debt, IPO statistics, S&P 500 constituent breadth, and optional Google Trends / media evidence. | partial — a reduced score (VIX, price acceleration, maybe a proxy breadth) is possible; the official 6+3 score is not yfinance-only | Phase changes are infrequent; overlay adjustments may be <30 round trips. Pair with a trading system for sample size. | portfolio overlay (index/ETF book) |
| — | IBD Follow-Through Day market-status cycle | ftd-detector | medium-term market cycle (weeks to months) | None published as exposure percentages. Use only as a regime label unless combined with the IBD TQQQ/QQQ policy or exposure-coach. | Rally/FTD invalidation is a regime failure (undercut of rally low), not a position stop. | True | Skill uses FMP for ^GSPC and ^IXIC (500 sessions replayed). Rules are OHLCV-only — yfinance can substitute. Prefer official indexes here, not QQQ/SPY, unless you accept the ETF-proxy caveat in the IBD skill. | yes for the status machine with yfinance on ^GSPC/^IXIC; not a complete money-managed strategy by itself | FTDs are relatively rare (a handful per cycle). Standalone would likely fail >=30 trades; use as the on/off switch for shortlist #1. | index / ETF regime |
| — | Stockbee momentum burst (4% / dollar / range-expansion triggers) | stockbee-momentum-burst-screener | short-term (skill text: 3-5 day swing; useful move over the next several sessions) | Handoff to position-sizer; reject if stop is too far for the account risk policy. No pack-level heat cap in this skill (use position-sizer 6-8% heat). | Trigger-day low. Exit template as above (3-5 session review; 10%+ one-day spike). | Triggers and the day-low stop are explicit; 'protect gains' / 'failed burst' still need a frozen numeric rule to backtest. | Skill uses FMP. Price/volume rules can be run on yfinance given a universe. | yes with a fixed universe and yfinance, but this is a short-term setup | High; should easily exceed 30. | single-stock |
| — | Stockbee exhaustion hammer (near-close reversal) | stockbee-exhaustion-hammer-screener | short-term (near-close entry; multi-day bounce context) | Handoff: review risk from entry reference to stop reference, portfolio heat, and market-regime gate. Details in scoring_system.md / position-sizer. | Nearby day-low stop (definable risk). | Qualitative checklist plus scripted filters; not a fully specified multi-day exit system in the methodology intro. | FMP (optional live quote bar). Price/volume core could use other OHLC. | partial (EOD hammers yes; true near-close timing no, without intraday data) | Likely >= 30 in a broad universe over several years, if filters are not extremely tight. | single-stock |
| — | Stockbee episodic pivot (catalyst Day-1 revaluation) | stockbee-episodic-pivot-analyzer | short to short-medium (multi-day or multi-week drift; Day-1 emphasis) | Size off risk to the EP-day low via position-sizer; catalyst quality is discretionary. | Implied EP-day low as the risk point (checklist); not a full exit playbook in ep_methodology.md intro. | Price/volume thresholds yes; catalyst classification is not fully mechanical without a news/earnings feed. | FMP plus a catalyst/news source. A 4% volume-shock screen alone is not the EP strategy as defined. | no, not as a true EP (catalyst required); a raw 4% gap screen would be a different, weaker rule | Depends on catalyst coverage; unknown. | single-stock |
| — | Stockbee 20% study (research of large upside events, not a trade plan) | stockbee-20pct-study | research, not a holding rule | None as a trading book. | None. | False | Historical prices plus catalyst taxonomy. | no as a strategy (it is a study design) | n/a | single-stock research |
| — | Post-earnings 5-factor scorer (gap, pre-trend, volume, MA200, MA50) | earnings-trade-analyzer | short to medium post-earnings window (not specified as a hold rule) | None complete (ranking only). | None in the scoring methodology. | Scoring yes; trade plan no. | FMP earnings + prices. | no as a standalone strategy (no exits); factors 2-5 are price-based if earnings dates exist | n/a until exits are added | single-stock |
| — | US undervalued-growth research screen (multi-factor rubric) | us-undervalued-growth-screener | long-term research / accumulation (implied), not specified as a trade hold | Priority ranking, not portfolio heat or risk-per-trade. | None mechanical. | Partially — many scores are judgmental; not a mechanical backtest recipe as a whole. | FMP and substantial fundamental research (skill is FMP-paid). | no | Low if used as a long-term watchlist. | single-stock |
| — | Parabolic short trade planner | parabolic-short-trade-planner | short-term / intraday-capable (intraday trigger playbook) | Short risk-management references exist (see short_risk_management.md); treat as a short-term tactical book. | Explicit invalidation rules in short_invalidation_rules.md (use that file as the stop/invalidate source; do not invent). | Planner is rules-based, but the horizon is short. | FMP (inventory). Intraday path needs intraday bars. | partial on daily bars only; full playbook needs intraday | Possibly >= 30 if the universe is wide; path-dependent. | single-stock (can apply to high-beta ETFs, but not written as an ETF book) |
| — | Shapiro COT crowding + news-failure + weekly confirmation gate | cot-contrarian-detector | medium-term (weekly confirmation), but the traded instruments are typically futures | Gate produces an action, not a full heat/risk book for an equity portfolio. | Depends on the weekly confirmation / invalidation side of the pipeline, not a simple equity % stop in the detector intro. | Pipeline is structured; not the first US stock/ETF backtest. | COT/CFTC plus prices; cot skill inventory lists FMP. News-failure analyzer also FMP. | partial at best (COT is public, but the full gate includes news reactions) | Low (crowded COT extremes are infrequent); may fail >= 30. | futures / maybe index ETFs as a proxy |
| — | Druckenmiller-style investment philosophy / conviction matrix | stanley-druckenmiller-investment | medium to long (macro swings), discretionary | Conviction-based concentration is discussed qualitatively; not a backtestable heat formula in isolation. | Thesis invalidation, not a coded stop table. | False | free / no API key (research / web), but not a price rule set | no (not mechanical) | n/a | discretionary, either |
| — | Macro regime detector (input to exposure-coach) | macro-regime-detector | medium to long regime | Indirect, via exposure-coach. | None. | Regime rules are documented in the methodology; still an input skill. | FMP (inventory). | partial if a free subset of indicators is frozen and documented | Few regime changes. | portfolio overlay |
| — | Market top detector (distribution / deterioration score) | market-top-detector | medium-term regime | Risk flag for exposure-coach (elevated/critical top risk cuts the ceiling). No standalone allocation table found as complete as the IBD TQQQ policy. | None complete. | Scoring is structured; treat as an overlay input. | FMP (inventory). | partial if the documented inputs are price/volume only; confirm against the methodology before coding | Few if used as a binary top call. | index / ETF overlay |
| — | Finviz filter presets (generic screen runner) | finviz-screener | n/a | None inherent. | None. | Filters are explicit if a preset is chosen; no default complete strategy. | Finviz Elite (paid) in typical use. | no | n/a | usually single-stock screens |
| — | Institutional 13F flow tracker | institutional-flow-tracker | long lag; not a swing trigger | None complete. | None. | False | FMP (inventory). | no (and lag/look-ahead must be handled carefully even with 13F data) | n/a | single-stock confirmation |
| — | Sector analyst / rotation notes | sector-analyst | medium-term (if used as rotation), but not specified as a coded book | None complete. | None. | False | Inventory: free / no API key (skill-dependent sources). | not as written — would require inventing a rotation rule, which this review must not do | n/a | sector ETFs would be the natural implementation, if rules were added later |
| — | Uptrend participation analyzer (input) | uptrend-analyzer | n/a (indicator) | Indirect via exposure-coach / breadth-chart-analyst. | None. | As an indicator, yes; as a standalone strategy, no. | Inventory: free / no API key (public uptrend dashboard CSVs in the breadth family). | as an input to shortlist #4, yes | n/a | market overlay |
| — | Crypto regime analyzer (0-100 score) | crypto-regime-analyzer | n/a for this project | Regime score may imply risk-on/off for crypto, but it is out of scope here. | Not reviewed as a US equity stop system. | Likely yes for crypto, but out of scope. | free public crypto data | out of scope (not US stocks/ETFs) | n/a | crypto |
| — | Options strategy advisor | options-strategy-advisor | varies (often shorter than the preferred horizon) | Structure-dependent; not imported as a first equity strategy. | Structure-dependent. | Not one frozen strategy. | FMP (inventory); options surfaces generally not free/yfinance-complete. | no | n/a | options on stocks/ETFs |

## 전략 상세 (인용 포함)

### IBD distribution-day risk classes with QQQ/TQQQ exposure and trailing-stop caps

- **id:** `ibd-dd-tqqq-qqq-exposure`
- **스킬:** `ibd-distribution-day-monitor`
- **함께 쓸 스킬:** `ftd-detector`, `position-sizer`, `drawdown-circuit-breaker`
- **파일:**
  - `skills/ibd-distribution-day-monitor/SKILL.md`
  - `skills/ibd-distribution-day-monitor/references/ibd_distribution_methodology.md`
  - `skills/ibd-distribution-day-monitor/references/tqqq_exposure_policy.md`
  - `skills/ftd-detector/references/ftd_methodology.md`
  - `skills/ftd-detector/references/post_ftd_guide.md`
- **규칙 요약:** Distribution Day on a named ETF (QQQ or SPY, not official index prints): close <= -0.2% vs prior close AND volume greater than the reference session (prior day, or last full session around early closes). A DD leaves the active count after 25 sessions or after a 5% gain from that DD close (invalidation_price_source default 'high', DD-day high never counts). Risk classes (deterministic): NORMAL if d25 <= 2; CAUTION if d25 >= 3; HIGH if d25 >= 5 OR d15 >= 3 OR d5 >= 2; SEVERE if d25 >= 6 OR d15 >= 4 OR (market_below_21ema_or_50ma AND d25 >= 5). The MA filter escalates to SEVERE only when both the 21-EMA and the 50-SMA are below the latest close (skills/ibd-distribution-day-monitor/references/ibd_distribution_methodology.md). TQQQ target exposure / trailing-stop cap: NORMAL 100% / base; CAUTION 75% / min(base, 7%); HIGH 50% / min(base, 5%) (alt: SWITCH_PARTIAL_TO_QQQ); SEVERE 25% / min(base, 3%) (alt: SWITCH_TO_QQQ_OR_CASH). QQQ: NORMAL 100%; CAUTION 100% no cut / min(base, 8%); HIGH 75% / min(base, 6%); SEVERE 50% / min(base, 5%). The skill never widens a tighter user base stop (skills/ibd-distribution-day-monitor/references/tqqq_exposure_policy.md). FTD companion (not a prescribed % book): correction = index close >= 3% below recent high with >= 3 down days; FTD on Day 4-10 of a rally attempt with gain >= 1.25% and volume > reference session. Market status: confirmed_uptrend / uptrend_under_pressure / market_in_correction. ftd-detector explicitly sets exposure_range = 'Not assessed' (skills/ftd-detector/references/post_ftd_guide.md).
- **자금 관리:** Whole-portfolio target exposure by risk class, faster cuts on TQQQ than QQQ because of 3x daily compounding. Share sizing is out of scope; hand off to position-sizer. Natural combination: apply TQQQ/QQQ policy for the book, use FTD/status only as a re-entry/regime label, and run drawdown-circuit-breaker on realized P&L.
- **손절:** Policy trailing-stop caps (tighter of user base_trailing_stop_pct and the cap above). No hard initial stop price is defined beyond that cap.
- **보유 기간:** medium-term swing / regime (25-session DD window; exposure held weeks to months)
- **기계적으로 코딩 가능한가:** True
- **데이터:** Skill implementation requires FMP OHLCV (inventory: paid/limited free tier). Rules themselves use only daily OHLCV for QQQ/SPY (and TQQQ if trading it). Free yfinance can substitute for a backtest. Caveat: skill notes QQQ history can be plan-gated on free FMP; QQQ is an ETF proxy, not ^IXIC; SPY is not ^GSPC.
- **무료 데이터 백테스트:** yes, if FMP is replaced with yfinance (or another free daily OHLCV source) for QQQ/SPY/TQQQ
- **주의:** Thresholds for the SEVERE MA filter and TQQQ bands are the skill's heuristics, not official IBD order instructions; the skill never executes orders. TQQQ starts 2010-02-11 (path-dependent leverage). Do not mix index and ETF volume series. Combine with FTD carefully: FTD does not publish exposure percentages.
- **매매 횟수:** Allocation changes: likely >= 30 over 2010-2026 (clusters several times a year). Full 100%-to-cash round trips may be fewer — confirm in the backtest against backtest-expert's >= 30 trades rule.
- **ETF vs 개별 주식:** ETF (QQQ/SPY timing; TQQQ/QQQ/cash book)
- **숏리스트 이유:** Most complete free-data, whole-portfolio money-management system in the pack for a medium-term US ETF book: explicit exposure targets, trailing-stop caps, and mechanical volume/price rules.

### Cointegration pair trade (z-score mean reversion, market-neutral)

- **id:** `pair-trade-mean-reversion`
- **스킬:** `pair-trade-screener`
- **함께 쓸 스킬:** `position-sizer`, `drawdown-circuit-breaker`
- **파일:**
  - `skills/pair-trade-screener/SKILL.md`
  - `skills/pair-trade-screener/references/trade_rules_and_reporting.md`
  - `skills/pair-trade-screener/references/methodology.md`
- **규칙 요약:** Within a sector (or other defined universe), keep pairs that are cointegrated (p < 0.05) with half-life < 60 days. Conservative entry: long the spread when z < -2.0 (buy A, short beta of B); short the spread when z > +2.0. Aggressive alternative: |z| >= 1.5. Primary exit: z crosses 0 (close both legs). Optional partial: exit 50% at |z| = 1.0, remainder at 0. Stops: exit if |z| > 3.0 (possible structural break) or -5% loss on the spread. Time stop: exit after 90 days if no mean reversion (skills/pair-trade-screener/references/trade_rules_and_reporting.md).
- **자금 관리:** Share-hedged sizing from price-level OLS beta: n_A = gross / (Price_A + beta x Price_B), n_B = beta x n_A. 10-20% of portfolio gross per pair; maximum 5-8 active pairs; avoid highly correlated pairs. Maximum loss per pair 2-3% of total portfolio; sum of pair risks <= 10%.
- **손절:** Exit if z-score extends beyond +/-3.0, or -5% loss on the spread; also a 90-day time-based exit.
- **보유 기간:** medium-term swing (half-life must be < 60 days; hard time stop 90 days)
- **기계적으로 코딩 가능한가:** True
- **데이터:** Skill requires FMP company-screener + historical prices. The trading rules are price-only once a universe is fixed. A free-data backtest can use yfinance on a predeclared universe (sector stocks or sector/industry ETF pairs).
- **무료 데이터 백테스트:** yes, with a fixed, predeclared universe and yfinance (do not use FMP screener walk-forward without a point-in-time membership file)
- **주의:** Cointegration must be estimated without look-ahead (rolling walk-forward). Stock-pair universes have survivorship/delisting bias unless a point-in-time list is used; ETF pairs (e.g. same-sector funds) reduce that bias. Short-leg borrow costs are not in the skill rules.
- **매매 횟수:** Should exceed 30 over ~10 years with several pairs and the conservative |z| >= 2.0 rule (more at 1.5).
- **ETF vs 개별 주식:** either (skill is written for sector stocks; ETF pairs are the cleaner free-data path)
- **숏리스트 이유:** Explicit market-neutral portfolio limits, hard stops, and a weeks-to-months holding period; mechanics are price-only and therefore free-data friendly once the universe is fixed.

### Minervini VCP breakout with worst-case risk, heat, and 2R targets

- **id:** `vcp-minervini-breakout-planner`
- **스킬:** `vcp-screener`
- **함께 쓸 스킬:** `breakout-trade-planner`, `position-sizer`, `drawdown-circuit-breaker`
- **파일:**
  - `skills/vcp-screener/SKILL.md`
  - `skills/vcp-screener/references/vcp_methodology.md`
  - `skills/vcp-screener/references/scoring_system.md`
  - `skills/breakout-trade-planner/SKILL.md`
  - `skills/breakout-trade-planner/references/minervini_entry_rules.md`
- **규칙 요약:** Universe: Stage 2 only, via Minervini's 7-point trend template (price > 150- and 200-day SMA; 150-day SMA > 200-day SMA; 200-day SMA up for 22+ days; price > 50-day SMA; price at least 25% above 52-week low; price within 25% of 52-week high; RS > 70). Pass threshold: 6 of 7 (score >= 85) before VCP detection (skills/vcp-screener/references/vcp_methodology.md). VCP: at least 2 contractions, each at least 25% tighter than the prior (ratio <= 0.75); T1 typically 8-35% for S&P 500 large caps (up to 50% small cap); duration 15-325 trading days. Buy when price moves above the last-contraction high (pivot) on volume >= 1.5x the 50-day average; never chase > 2% above pivot in the planner (methodology also mentions never chase > 5% in scoring). Planner prices: signal_entry = pivot * (1 + pivot_buffer_pct/100) default buffer 0.1%; worst_entry = pivot * (1 + max_chase_pct/100) default 2%; stop_loss = last_contraction_low * (1 - stop_buffer_pct/100) default 1%. Gate: valid_vcp, rating good/strong/textbook, risk_pct_worst <= 8.0%; breakout state also needs volume confirmation and price <= worst_entry (skills/breakout-trade-planner/SKILL.md). Take-profit default 2.0R from worst_entry. Rating size multipliers: Textbook 90+ -> 1.75x; Strong 80-89 -> 1.0x; Good 70-79 -> 0.75x; Developing 60-69 -> 0x watch only.
- **자금 관리:** Planner defaults: --risk-pct 0.5 (account risk per trade), --max-position-pct 10, --max-sector-pct 30, --max-portfolio-heat-pct 6.0, rating multipliers as above. Methodology text also says risk from entry to stop should be 5-8% (price distance, not account risk) and textbook 1.5-2x normal size (skills/vcp-screener/references/vcp_methodology.md). Use planner numbers when they differ; do not silently mix the two size tables.
- **손절:** Primary: last contraction low minus a 1% buffer (planner default). Methodology: place stop 1-2% below the last contraction low. Reject if risk from worst_entry to stop > 8%. Target 2R.
- **보유 기간:** medium-term swing (base lasts weeks to many months; trade is held for a 2R target, typically weeks to months, not a day trade). Planner also has an optional 5-minute confirmation mode — treat that as execution microstructure, not the holding period.
- **기계적으로 코딩 가능한가:** True
- **데이터:** Skill implementation uses FMP (inventory: paid/limited free tier), default S&P 500-style universe. Pattern, trend template, and volume rules are price/volume only (RS needs a benchmark such as SPY/^GSPC). A free-data backtest can use yfinance if the universe is supplied.
- **무료 데이터 백테스트:** yes for a fixed universe with yfinance prices/volume; not one-click with the skill's FMP screener
- **주의:** Current S&P 500 membership is a survivorship-biased universe — use point-in-time constituents if possible. VCP detection has many parameters (trend-min-score, wide-and-loose 15%, SMA200 extension 50%, etc.). 5-minute confirmation is short-term microstructure and should be skipped or simplified (daily close above pivot) for a first swing backtest. Never-chase 2% vs 5% language differs between planner and scoring doc — pick one and freeze it.
- **매매 횟수:** Across a large-cap universe over 10+ years, valid breakouts should be able to exceed 30; a single-ticker study will not.
- **ETF vs 개별 주식:** single-stock (S&P 500 names); not an ETF rotation rule
- **숏리스트 이유:** Best trade-level money-management block in the pack (0.5% risk, 6% heat, sector/position caps, 2R, hard stop). Fits medium-term swing. First backtest needs a point-in-time or fixed universe and daily (not 5-minute) fills.

### S&P 500 200-day breadth exposure zones plus 8MA/200MA timing signals

- **id:** `breadth-exposure-and-200ma-timing`
- **스킬:** `market-breadth-analyzer`
- **함께 쓸 스킬:** `breadth-chart-analyst`, `exposure-coach`, `position-sizer`, `ibd-distribution-day-monitor`
- **파일:**
  - `skills/market-breadth-analyzer/SKILL.md`
  - `skills/market-breadth-analyzer/references/breadth_analysis_methodology.md`
  - `skills/breadth-chart-analyst/SKILL.md`
  - `skills/breadth-chart-analyst/references/breadth_chart_methodology.md`
- **규칙 요약:** market-breadth-analyzer scores six components on TraderMonty public CSVs (2016-present, about 2,500 daily rows, no API key) into a 0-100 composite and a recommended equity exposure: 80-100 Strong -> 90-100% exposure, wide stops; 60-79 Healthy -> 75-90%; 40-59 Neutral -> 60-75%, tighter stops; 20-39 Weakening -> 40-60%, raise cash; 0-19 Critical -> 25-40%, capital preservation (skills/market-breadth-analyzer/references/breadth_analysis_methodology.md). If the 8MA direction modifier is negative in C1 or C2, append caution: reduce new size and tighten stops. breadth-chart-analyst (same family of charts) states explicit timing rules: S&P 500 Breadth Index (200-day MA based) — red dashed 73% overheating, blue dashed 23% extreme oversold; BUY when the 8MA reverses from a trough (especially below 23%); SELL when the 200MA forms a peak (typically near/above 73%). Uptrend Stock Ratio (tactical): about 10% short-term bottom, about 40% short-term top; ENTER LONG when color changes from red to green (especially from <10-15%); EXIT LONG when color changes from green to red (especially from >35-40%) (skills/breadth-chart-analyst/SKILL.md).
- **자금 관리:** Whole-portfolio equity exposure bands 90-100 / 75-90 / 60-75 / 40-60 / 25-40 by zone. Binary 8MA/200MA timing is a simpler risk-on/risk-off overlay; prefer the zone map if the goal is portfolio management. Can be combined with exposure-coach ceilings (tighter of the two).
- **손절:** Zone table only says 'wide stops' vs 'tighter stops' — no price formula. Combine with position-sizer ATR stops or the IBD trailing-stop caps if a hard stop is required. The chart-analyst SELL / color-change rules are exit signals, not stops.
- **보유 기간:** Strategic 200MA-breadth signals are medium to long term; 8MA troughs and uptrend-ratio color changes are shorter (tactical, days to weeks). Prefer the strategic/exposure-zone layer for a medium/long preference; treat the tactical color-change layer as optional and secondary.
- **기계적으로 코딩 가능한가:** Exposure zones and the listed BUY/SELL triggers are explicit. '8MA reverses from a trough' still needs a mechanical trough definition in code (the scripts detect values; freeze the rule before backtesting).
- **데이터:** Free public CSVs: tradermonty.github.io/market-breadth-analysis/market_breadth_data.csv and uptrend-dashboard CSVs. No API key. History cited as 2016-present. Apply the exposure to SPY or QQQ via yfinance.
- **무료 데이터 백테스트:** yes, on the public breadth CSVs plus a free ETF price series, starting 2016
- **주의:** CSV start (~2016) is a short sample for rare 200MA-peak exits — those alone may fail the >= 30 trade rule. Implement the 5-zone exposure map (more frequent adjustments) rather than only peak/trough binary trades. Do not rely on the deprecated OpenCV chart-image path. Uptrend-ratio color changes are more tactical than the preferred horizon — deprioritize that layer.
- **매매 횟수:** Binary 200MA-peak sells: possibly well under 30 since 2016. Zone-based exposure changes: more numerous; still verify count in the backtest.
- **ETF vs 개별 주식:** ETF overlay (typically SPY/QQQ)
- **숏리스트 이유:** Free data, portfolio-level exposure bands, and a medium/long strategic horizon. Native stop rule is weak, so pair it with ATR or IBD trailing caps. Watch the sample-size/trade-count issue if someone codes only the rare 200MA peaks.

### Kanchi dividend SOP (40/30/30 accumulation) plus dividend-growth RSI pullback entries

- **id:** `kanchi-dividend-growth-pullback`
- **스킬:** `kanchi-dividend-sop`
- **함께 쓸 스킬:** `dividend-growth-pullback-screener`, `value-dividend-screener`, `position-sizer`, `portfolio-manager`
- **파일:**
  - `skills/kanchi-dividend-sop/SKILL.md`
  - `skills/kanchi-dividend-sop/references/default-thresholds.md`
  - `skills/dividend-growth-pullback-screener/SKILL.md`
  - `skills/dividend-growth-pullback-screener/references/rsi_oversold_strategy.md`
  - `skills/value-dividend-screener/references/screening_methodology.md`
- **규칙 요약:** Kanchi is a long-term income SOP, not a day-trade screen. Step 1: regular forward yield vs a profile floor (income-now 4.0% / balanced 3.0-3.5% / growth-first 1.5-2.5%); default baseline yield >= 3.5%; extreme yield >= 8.0% is a trap flag. Cuts or suspensions FAIL; variable policy FAIL; freeze is HOLD-REVIEW. Step 2 safety defaults: EPS payout <= 70% (70-85% caution), FCF payout <= 80% (>100% high risk), interest coverage >= 3.0x, 5y revenue and EPS CAGR > 0, dividends non-declining. Step 5 entry: current yield >= 5-year average + alpha (default +0.5pp; mega-cap +0.3pp; higher-vol +0.8 to +1.0pp) and/or a target valuation multiple. Execution: split orders 40% -> 30% -> 30%; if t1_blocked or pre_order_blockers, first tranche is blocked or cut to a <= 20% tracking tranche — not 40% (skills/kanchi-dividend-sop/SKILL.md, references/default-thresholds.md). CLI currently withholds Step 5 buy targets until a regular-only 5y average exists (Issue #769) — do not invent a substitute price in a backtest without documenting that limitation. Dividend-growth pullback screen (skills/dividend-growth-pullback-screener/SKILL.md): yield >= 1.5%, mcap >= $2B, NYSE/NASDAQ, 3-year dividend CAGR >= 12%, no cuts in 4 years, payout < 80% earnings and < 100% FCF (REIT FFO < 80%), positive 3y revenue and EPS, D/E < 2.0, then 14-day RSI <= 40. Entry tree (references/rsi_oversold_strategy.md): wait for RSI to turn up through 30 if RSI < 30; scale 50% then 50%; RSI 31-35 full size; RSI 36-40 full size. After entry, hold for the long-term dividend-growth thesis (documented 5-10 years) unless a stop or fundamental exit fires. Value-dividend companion filters: yield >= 3.5%, P/E <= 20, P/B <= 2.0, 3y dividend CAGR >= 5%, positive 3y revenue/EPS trend; sell on dividend cut, deteriorating fundamentals, payout > 100%, debt spike, or extreme valuation (e.g. P/E > 30) (skills/value-dividend-screener/references/screening_methodology.md).
- **자금 관리:** Kanchi portfolio defaults: 15-30 positions; max single position at cost <= 8%; max sector <= 25%; high-yield bucket (REIT/telecom/utilities combined) <= 35%. Tranche 40/30/30 (or <= 20% tracking if blocked). RSI path: 50/50 scale-in at extreme oversold. Combine with position-sizer (1% risk) only where a stop is also used; do not also size a Kanchi 8% slot at 1% risk without reconciling the two budgets.
- **손절:** Dividend-growth RSI doc: RSI <= 25 -> wait and use a wide 8-10% stop; RSI 26-30 -> 5-8%; RSI 31-35 -> 5%; RSI 36-40 -> tight 3-5% below entry. Exit immediately on stop, or on fundamental deterioration (dividend growth slowing, payout approaching 100%, revenue/EPS turning negative) regardless of RSI. Kanchi SOP emphasizes invalidation via thesis/structural-event blockers more than a % price stop; value-dividend 'when to sell' is fundamental (cut, payout > 100%, P/E > 30 example), not a tight daily stop.
- **보유 기간:** long-term accumulation (Kanchi tranches; RSI recovery 2-12 weeks is only the entry window; documented hold 5-10 years if the thesis is intact)
- **기계적으로 코딩 가능한가:** Screens, floors, tranches, and RSI stop bands are explicit. Some Kanchi safety/event steps and the current withheld 5y-average target require research or are blocked in the live CLI — a backtest must freeze a simplified, fully numeric subset and say so.
- **데이터:** FMP (and optional Finviz Elite for the screeners). Point-in-time fundamentals, regular dividends, and yields — not yfinance prices alone. Inventory marks these skills as paid/limited free tier.
- **무료 데이터 백테스트:** no — not honestly, without a fundamental/dividend history database; do this after the free-data shortlist, or later if a fundamental source is added
- **주의:** Survivorship bias is severe if today's aristocrats are screened backward. The skill's 'Backtesting Results (2010-2020)' in rsi_oversold_strategy.md uses only MSFT/V/MA/AAPL and claims 100% 5-year wins — that is a cherry-picked, survivor sample, not a pack-verified backtest; do not treat it as evidence. Issue #769 currently withholds mechanical buy targets in the CLI.
- **매매 횟수:** Entries can exceed 30 over 10-15 years in a broad quality universe; a 15-30 name long-term book will have fewer exits. If holds last years, the >= 30 round-trip rule may fail unless the backtest counts tranche adds and RSI re-entries.
- **ETF vs 개별 주식:** single-stock (optional REIT/BDC/ETF in Kanchi's satellite bucket)
- **숏리스트 이유:** Best long-term accumulation system in the pack (tranches, position/sector caps, explicit pullback stops). Matches a gradual-buying preference, but it needs fundamentals, so it should be queued after the free-data ETF/pair/VCP tests.

### PEAD weekly red-candle breakout

- **id:** `pead-weekly-red-candle`
- **스킬:** `pead-screener`
- **함께 쓸 스킬:** `position-sizer`, `drawdown-circuit-breaker`
- **파일:**
  - `skills/pead-screener/SKILL.md`
  - `skills/pead-screener/references/pead_strategy.md`
  - `skills/pead-screener/references/entry_exit_rules.md`
- **규칙 요약:** Universe: stocks with a >= 3% earnings-day gap-up (5%+ preferred), price > $10, ADV20 >= $25M, within a 5-week monitoring window from the earnings date. A clear red weekly candle must form (not a doji or inside bar). Entry: weekly close above that red candle's high on a green weekly candle (close >= open), preferably with week volume above the 4-week average; enter after the Friday close. Use the most recent red candle if several form (and consider reducing size). Gap-and-go names with no red candle are not candidates (skills/pead-screener/references/entry_exit_rules.md).
- **자금 관리:** Risk 1-2% of portfolio per trade; position = (portfolio x risk%) / (entry - stop). Never larger than 1% of ADV20. Maximum 3-5 PEAD positions at once; diversify sectors; reduce size if several are open.
- **손절:** Hard stop below the red candle low. Primary target 2R. Optional: after 1R move stop to breakeven; after 1.5R trail 1R below price. Time exit: consider closing if the target is not reached within 4 weeks of entry (drift weakens after 6-8 weeks post-earnings).
- **보유 기간:** medium-term swing (weeks; 5-week monitor, about 4-week time stop)
- **기계적으로 코딩 가능한가:** True
- **데이터:** Earnings dates + gap vs prior close + weekly OHLCV + ADV. Skill uses FMP. Earnings calendar is the blocker for a prices-only backtest.
- **무료 데이터 백테스트:** partial — prices are free; a historical earnings calendar is not in yfinance reliably
- **주의:** Needs a point-in-time earnings calendar. Weekly timing (Friday close) must be respected to avoid look-ahead. Liquidity/price filters reduce small-cap PEAD, which academic work often finds stronger.
- **매매 횟수:** Should exceed 30 over ~10 years if the universe is broad (many names x 4 quarters).
- **ETF vs 개별 주식:** single-stock
- **숏리스트 이유:** Strong MM + medium-term swing, but earnings data keeps it off the free-data-first five.

### CANSLIM 7-component screen with score-based position bands

- **id:** `canslim-screener`
- **스킬:** `canslim-screener`
- **함께 쓸 스킬:** `ibd-distribution-day-monitor`, `ftd-detector`, `vcp-screener`, `position-sizer`
- **파일:**
  - `skills/canslim-screener/SKILL.md`
  - `skills/canslim-screener/references/scoring_system.md`
  - `skills/canslim-screener/references/scoring_overview.md`
  - `skills/canslim-screener/references/canslim_methodology.md`
- **규칙 요약:** Full 7-component O'Neil weights: C 15%, A 20%, N 15%, S 15%, L 20%, I 10%, M 5%. Phase 3 bands: 90-100 immediate buy, aggressive 15-20% position; 80-89 strong buy 10-15%; 70-79 buy on pullback 10-15%; 60-69 watchlist / 5-10% on pullback; 50-59 watchlist; <50 do not buy (skills/canslim-screener/references/scoring_system.md). Phase 2 minimum component thresholds (if used): C 60, A 50, N 40, S 40, I 40, M 40 (C described as 18%+ quarterly EPS growth; A as 25%+ annual CAGR). L uses weighted RS = 0.40*rel_3m + 0.30*rel_6m + 0.30*rel_12m vs a benchmark (default ^GSPC). This is a ranked screen plus sizing bands, not a complete entry/stop/exit system — pair with VCP/planner or IBD market timing for exits.
- **자금 관리:** Score-based position weights of 15-20% / 10-15% / 5-10%. These are much more aggressive than position-sizer (1% risk, 10% max position) and Kanchi (<= 8% at cost). Do not use 15-20% slots without reconciling with the 1% risk / 6-8% heat rules.
- **손절:** Not specified in the screener scoring docs (CANSLIM tradition is often a tight 7-8% stop, but that number is not cited here and must not be invented).
- **보유 기간:** medium-term growth swing (weeks to months), if combined with a pivot entry; the screener itself has no hold period
- **기계적으로 코딩 가능한가:** Scoring is explicit; entry/exit/stop are not a complete mechanical strategy in this skill alone.
- **데이터:** FMP (earnings, financials, institutional, prices, VIX) plus optional Finviz institutional fallback. Free tier about 35 names/run.
- **무료 데이터 백테스트:** no (fundamentals + institutional sponsorship)
- **주의:** Survivorship if the universe is today's leaders. M is a market-timing gate, not a stock pick. Incomplete as a standalone backtest until stops/exits are taken from another cited skill (e.g. breakout-trade-planner or IBD).
- **매매 횟수:** Depends on universe and how often the screen is refreshed; unknown until exits are defined.
- **ETF vs 개별 주식:** single-stock

### Value-dividend quality screen (hold for income, fundamental sells)

- **id:** `value-dividend-screen`
- **스킬:** `value-dividend-screener`
- **함께 쓸 스킬:** `kanchi-dividend-sop`, `portfolio-manager`
- **파일:**
  - `skills/value-dividend-screener/SKILL.md`
  - `skills/value-dividend-screener/references/screening_methodology.md`
- **규칙 요약:** Filters: dividend yield >= 3.5% (and not so high as to signal risk; >8% often unsustainable), P/E <= 20, P/B <= 2.0, 3-year dividend CAGR >= 5% with no cuts (one flat year allowed), positive 3-year revenue and EPS trend, sustainability flag if payout < 80% and FCF payout < 100%, plus financial-health and a 0-100 quality/composite score. Best practices: diversify across top 20, rescreen quarterly or semi-annually, hold long term. When to sell: dividend cut; revenue/EPS declining multiple quarters; payout > 100%; debt spike; better higher-scoring names; valuation extreme (P/E > 30, for example).
- **자금 관리:** Diversify; do not concentrate in the top 5; spread across top 20; monitor sector exposure. No per-trade risk % or heat cap in this skill (use Kanchi or portfolio-manager caps).
- **손절:** No price stop. Fundamental/valuation exits only (cut, payout > 100%, P/E > 30 example).
- **보유 기간:** long-term accumulation
- **기계적으로 코딩 가능한가:** Entry filters yes; position sizing incomplete; some sell rules are qualitative ('debt spike', 'multiple quarters').
- **데이터:** FMP required; Finviz Elite recommended for pre-filter. Stock-screener endpoint not on FMP free plan (as of 2026-11, per SKILL.md).
- **무료 데이터 백테스트:** no
- **주의:** Survivorship and sector bias (utilities, staples, REITs). Complements Kanchi (shortlist #5) rather than a separate first backtest.
- **매매 횟수:** Low turnover; may struggle to reach 30 exits over a decade.
- **ETF vs 개별 주식:** single-stock

### Bubble-O-Meter phase matrix (risk budget, ATR trailing stop, stair-step profits)

- **id:** `bubble-ometer-exposure`
- **스킬:** `us-market-bubble-detector`
- **함께 쓸 스킬:** `exposure-coach`, `position-sizer`, `market-breadth-analyzer`
- **파일:**
  - `skills/us-market-bubble-detector/SKILL.md`
  - `skills/us-market-bubble-detector/references/quick_reference_en.md`
  - `skills/us-market-bubble-detector/references/bubble_framework.md`
- **규칙 요약:** Score 6 quantitative indicators (0-2 each) plus 3 qualitative adjustments (0-1 each, +3 max) for a 0-15 total. Quant: Put/Call (>0.85 / 0.70-0.85 / <0.70); VIX+new highs (VIX>15 or >10% from highs / VIX 12-15 and near highs / VIX<12 and index within 5% of 52w high); margin debt YoY (<=+10% or negative / +10-20% / +20% and ATH); IPO overheating; breadth anomaly (>60% / 45-60% / new high and <45% of S&P 500 above 50DMA); 3-month return percentile (<85 / 85-95 / >95). Action matrix: Normal 0-4 risk budget 100%, normal entry, stop 2.0 ATR; Caution 5-7 budget 70-80%, 50% reduced entry, take 25% at +20%, stop 1.8 ATR; Elevated 8-9 budget 50-70%, selective entry, 40% at +20%, stop 1.6 ATR; Euphoria 10-12 budget 40-50%, entries stopped, 50% at +20%, stop 1.5 ATR; Critical 13-15 budget 20-30%, entries stopped, 75-100% profit-taking now, stop 1.2 ATR (skills/us-market-bubble-detector/references/quick_reference_en.md). Trailing stop = price - ATR20 x phase multiplier. Optional stair-step sells 25% at +20/40/60/80%. YES/NO qualitative questions alone must not set a phase; missing required data means no phase/action.
- **자금 관리:** Whole-portfolio risk budget 100 / 70-80 / 50-70 / 40-50 / 20-30% and reduced or halted new entries by phase.
- **손절:** Phase-scaled ATR trailing stop (2.0 / 1.8 / 1.6 / 1.5 / 1.2 x 20-day ATR) plus optional stair-step profit taking.
- **보유 기간:** medium to long (regime overlay on an existing book)
- **기계적으로 코딩 가능한가:** The matrix and ATR formula are explicit; qualitative +1s and some inputs (IPO, margin debt, P/C) need carefully dated sources.
- **데이터:** Inventory: free / no API key (yfinance/Yahoo ok) for VIX and index prices. Full score also needs CBOE Put/Call, FINRA margin debt, IPO statistics, S&P 500 constituent breadth, and optional Google Trends / media evidence.
- **무료 데이터 백테스트:** partial — a reduced score (VIX, price acceleration, maybe a proxy breadth) is possible; the official 6+3 score is not yfinance-only
- **주의:** Do not backtest a homemade 3-indicator subset and call it the pack's Bubble-O-Meter. Qualitative points are easy to overfit after the fact. This is an overlay, not an entry system.
- **매매 횟수:** Phase changes are infrequent; overlay adjustments may be <30 round trips. Pair with a trading system for sample size.
- **ETF vs 개별 주식:** portfolio overlay (index/ETF book)

### IBD Follow-Through Day market-status cycle

- **id:** `ftd-market-status`
- **스킬:** `ftd-detector`
- **함께 쓸 스킬:** `ibd-distribution-day-monitor`, `exposure-coach`
- **파일:**
  - `skills/ftd-detector/SKILL.md`
  - `skills/ftd-detector/references/ftd_methodology.md`
  - `skills/ftd-detector/references/post_ftd_guide.md`
- **규칙 요약:** See also shortlist #1. Qualifying correction, Day 1, Day 4-10 FTD (>=1.25% up, volume > reference), invalidation on undercut of the frozen rally low, or expiry on the would-be Day 11. Status: confirmed_uptrend, uptrend_under_pressure (>=5 DDs, or close below 50-SMA after first regain, or close below FTD-day low as a warning/cap), market_in_correction (6+ DDs and close below 50-SMA, undercut, or >=10% drawdown from post-FTD peak). Uptrend can resume on a new high without an FTD (FTD_RESUME_NEW_HIGH, default pre_correction_high). The skill states that 5/6 DD counts, the 50-SMA, and the 10% drawdown are unverified, uncalibrated model choices. exposure_range is always 'Not assessed'.
- **자금 관리:** None published as exposure percentages. Use only as a regime label unless combined with the IBD TQQQ/QQQ policy or exposure-coach.
- **손절:** Rally/FTD invalidation is a regime failure (undercut of rally low), not a position stop.
- **보유 기간:** medium-term market cycle (weeks to months)
- **기계적으로 코딩 가능한가:** True
- **데이터:** Skill uses FMP for ^GSPC and ^IXIC (500 sessions replayed). Rules are OHLCV-only — yfinance can substitute. Prefer official indexes here, not QQQ/SPY, unless you accept the ETF-proxy caveat in the IBD skill.
- **무료 데이터 백테스트:** yes for the status machine with yfinance on ^GSPC/^IXIC; not a complete money-managed strategy by itself
- **주의:** Do not invent exposure % from FTD quality scores (80-100 'Strong' etc. are explicitly 'Not assessed' for sizing).
- **매매 횟수:** FTDs are relatively rare (a handful per cycle). Standalone would likely fail >=30 trades; use as the on/off switch for shortlist #1.
- **ETF vs 개별 주식:** index / ETF regime

### Stockbee momentum burst (4% / dollar / range-expansion triggers)

- **id:** `stockbee-momentum-burst`
- **스킬:** `stockbee-momentum-burst-screener`
- **함께 쓸 스킬:** `position-sizer`
- **파일:**
  - `skills/stockbee-momentum-burst-screener/SKILL.md`
  - `skills/stockbee-momentum-burst-screener/references/entry_exit_rules.md`
  - `skills/stockbee-momentum-burst-screener/references/momentum_burst_methodology.md`
- **규칙 요약:** End-of-day / near-close candidate scan, not an automatic buy list. Trigger families: (1) close >= 4% above prior close, volume > prior day and above a liquidity floor; (2) close - open >= $0.90 (default) for higher-priced names; (3) range expansion (see methodology). Entry reference = latest close; stop reference = trigger-day low; position_size = account_risk_dollars / (entry - stop), handed to position-sizer. Default exit template: stop out if the trigger-day low fails; review after 3-5 sessions; protect gains if the stock advances abnormally fast, especially a 10%+ move in one session; treat a full signal reversal or no follow-through after several sessions as a failed burst. A 4% trigger is not enough by itself.
- **자금 관리:** Handoff to position-sizer; reject if stop is too far for the account risk policy. No pack-level heat cap in this skill (use position-sizer 6-8% heat).
- **손절:** Trigger-day low. Exit template as above (3-5 session review; 10%+ one-day spike).
- **보유 기간:** short-term (skill text: 3-5 day swing; useful move over the next several sessions)
- **기계적으로 코딩 가능한가:** Triggers and the day-low stop are explicit; 'protect gains' / 'failed burst' still need a frozen numeric rule to backtest.
- **데이터:** Skill uses FMP. Price/volume rules can be run on yfinance given a universe.
- **무료 데이터 백테스트:** yes with a fixed universe and yfinance, but this is a short-term setup
- **주의:** Deprioritized: preferred horizon is medium swing or long accumulation, not 3-5 day bursts. Near-close operations add execution complexity.
- **매매 횟수:** High; should easily exceed 30.
- **ETF vs 개별 주식:** single-stock

### Stockbee exhaustion hammer (near-close reversal)

- **id:** `stockbee-exhaustion-hammer`
- **스킬:** `stockbee-exhaustion-hammer-screener`
- **함께 쓸 스킬:** `position-sizer`
- **파일:**
  - `skills/stockbee-exhaustion-hammer-screener/SKILL.md`
  - `skills/stockbee-exhaustion-hammer-screener/references/exhaustion_hammer_methodology.md`
  - `skills/stockbee-exhaustion-hammer-screener/references/scoring_system.md`
- **규칙 요약:** Not a generic hammer screen. Pattern: liquid/quality name with prior momentum; a recent high then several days or weeks of selling; a final push lower that undercuts a short-term low; buyers before the close (long lower wick, close in the upper part of the daily range); a nearby day-low stop. Intended timing: near-close, about two minutes before the regular close. Manual review required. Does not place orders or replace risk sizing.
- **자금 관리:** Handoff: review risk from entry reference to stop reference, portfolio heat, and market-regime gate. Details in scoring_system.md / position-sizer.
- **손절:** Nearby day-low stop (definable risk).
- **보유 기간:** short-term (near-close entry; multi-day bounce context)
- **기계적으로 코딩 가능한가:** Qualitative checklist plus scripted filters; not a fully specified multi-day exit system in the methodology intro.
- **데이터:** FMP (optional live quote bar). Price/volume core could use other OHLC.
- **무료 데이터 백테스트:** partial (EOD hammers yes; true near-close timing no, without intraday data)
- **주의:** Deprioritized as short-term / near-close. Intraday wick quality is not in daily closes.
- **매매 횟수:** Likely >= 30 in a broad universe over several years, if filters are not extremely tight.
- **ETF vs 개별 주식:** single-stock

### Stockbee episodic pivot (catalyst Day-1 revaluation)

- **id:** `stockbee-episodic-pivot`
- **스킬:** `stockbee-episodic-pivot-analyzer`
- **함께 쓸 스킬:** `position-sizer`
- **파일:**
  - `skills/stockbee-episodic-pivot-analyzer/SKILL.md`
  - `skills/stockbee-episodic-pivot-analyzer/references/ep_methodology.md`
  - `skills/stockbee-episodic-pivot-analyzer/references/handoff_rules.md`
  - `skills/stockbee-episodic-pivot-analyzer/references/catalyst_quality.md`
- **규칙 요약:** Day-1 recognition of a catalyst-driven revaluation (earnings, guidance, FDA, M&A, contract, etc.) that can drift for multiple days or weeks. Strong Day 1 checklist: discrete catalyst; gap or same-day move >= 4%; volume shock (ideally 3x average or 9M+ shares); close in the upper part of the range; risk to EP-day low small enough to size; not already extremely extended; adequate liquidity.
- **자금 관리:** Size off risk to the EP-day low via position-sizer; catalyst quality is discretionary.
- **손절:** Implied EP-day low as the risk point (checklist); not a full exit playbook in ep_methodology.md intro.
- **보유 기간:** short to short-medium (multi-day or multi-week drift; Day-1 emphasis)
- **기계적으로 코딩 가능한가:** Price/volume thresholds yes; catalyst classification is not fully mechanical without a news/earnings feed.
- **데이터:** FMP plus a catalyst/news source. A 4% volume-shock screen alone is not the EP strategy as defined.
- **무료 데이터 백테스트:** no, not as a true EP (catalyst required); a raw 4% gap screen would be a different, weaker rule
- **주의:** Deprioritized relative to medium/long systems. Do not backtest a gap-only proxy and call it EP.
- **매매 횟수:** Depends on catalyst coverage; unknown.
- **ETF vs 개별 주식:** single-stock

### Stockbee 20% study (research of large upside events, not a trade plan)

- **id:** `stockbee-20pct-study`
- **스킬:** `stockbee-20pct-study`
- **파일:**
  - `skills/stockbee-20pct-study/SKILL.md`
  - `skills/stockbee-20pct-study/references/methodology.md`
  - `skills/stockbee-20pct-study/references/cohort_mining_rules.md`
- **규칙 요약:** A study/cohort miner of historical ~20% moves and catalysts, not a specified entry/exit/sizing strategy.
- **자금 관리:** None as a trading book.
- **손절:** None.
- **보유 기간:** research, not a holding rule
- **기계적으로 코딩 가능한가:** False
- **데이터:** Historical prices plus catalyst taxonomy.
- **무료 데이터 백테스트:** no as a strategy (it is a study design)
- **주의:** Do not treat study hits as a tradable signal.
- **매매 횟수:** n/a
- **ETF vs 개별 주식:** single-stock research

### Post-earnings 5-factor scorer (gap, pre-trend, volume, MA200, MA50)

- **id:** `earnings-trade-analyzer`
- **스킬:** `earnings-trade-analyzer`
- **함께 쓸 스킬:** `pead-screener`
- **파일:**
  - `skills/earnings-trade-analyzer/SKILL.md`
  - `skills/earnings-trade-analyzer/references/scoring_methodology.md`
- **규칙 요약:** Scores recent post-earnings stocks: Gap Size 25%, Pre-Earnings Trend 30%, Volume Trend 20%, MA200 position 15%, MA50 position 10%, letter grade A-D. Complements PEAD but does not itself define weekly-candle entry, stop, or 2R exit.
- **자금 관리:** None complete (ranking only).
- **손절:** None in the scoring methodology.
- **보유 기간:** short to medium post-earnings window (not specified as a hold rule)
- **기계적으로 코딩 가능한가:** Scoring yes; trade plan no.
- **데이터:** FMP earnings + prices.
- **무료 데이터 백테스트:** no as a standalone strategy (no exits); factors 2-5 are price-based if earnings dates exist
- **주의:** Use as a filter on PEAD, not as a first backtest.
- **매매 횟수:** n/a until exits are added
- **ETF vs 개별 주식:** single-stock

### US undervalued-growth research screen (multi-factor rubric)

- **id:** `us-undervalued-growth`
- **스킬:** `us-undervalued-growth-screener`
- **함께 쓸 스킬:** `position-sizer`
- **파일:**
  - `skills/us-undervalued-growth-screener/SKILL.md`
  - `skills/us-undervalued-growth-screener/references/methodology.md`
  - `skills/us-undervalued-growth-screener/references/scoring-rubric.md`
- **규칙 요약:** Analyst-style growth-at-a-reasonable-price rubric (revenue/EPS visibility, organic vs acquisition growth, valuation bands such as preferred forward valuation, P/E 21-30 with 20%+ per-share growth, etc.). Hard failures include non-positive FCF when applicable, negative ROIC, excessive leverage, unsupported extreme valuation, or negative revenue and per-share growth. Guideline misses do not automatically reject. Not a complete entry/stop/rebalance system.
- **자금 관리:** Priority ranking, not portfolio heat or risk-per-trade.
- **손절:** None mechanical.
- **보유 기간:** long-term research / accumulation (implied), not specified as a trade hold
- **기계적으로 코딩 가능한가:** Partially — many scores are judgmental; not a mechanical backtest recipe as a whole.
- **데이터:** FMP and substantial fundamental research (skill is FMP-paid).
- **무료 데이터 백테스트:** no
- **주의:** Easy to overfit qualitative scores. Survivorship and look-ahead in visibility fields.
- **매매 횟수:** Low if used as a long-term watchlist.
- **ETF vs 개별 주식:** single-stock

### Parabolic short trade planner

- **id:** `parabolic-short-planner`
- **스킬:** `parabolic-short-trade-planner`
- **함께 쓸 스킬:** `position-sizer`
- **파일:**
  - `skills/parabolic-short-trade-planner/SKILL.md`
  - `skills/parabolic-short-trade-planner/references/parabolic_short_methodology.md`
  - `skills/parabolic-short-trade-planner/references/short_invalidation_rules.md`
  - `skills/parabolic-short-trade-planner/references/short_risk_management.md`
  - `skills/parabolic-short-trade-planner/references/intraday_trigger_playbook.md`
- **규칙 요약:** Plans short entries in parabolic extensions with invalidation and risk-management rules, including an intraday trigger playbook.
- **자금 관리:** Short risk-management references exist (see short_risk_management.md); treat as a short-term tactical book.
- **손절:** Explicit invalidation rules in short_invalidation_rules.md (use that file as the stop/invalidate source; do not invent).
- **보유 기간:** short-term / intraday-capable (intraday trigger playbook)
- **기계적으로 코딩 가능한가:** Planner is rules-based, but the horizon is short.
- **데이터:** FMP (inventory). Intraday path needs intraday bars.
- **무료 데이터 백테스트:** partial on daily bars only; full playbook needs intraday
- **주의:** Deprioritized: short-term and short-only, against a medium/long long-side accumulation preference. Short borrow costs are not necessarily modeled.
- **매매 횟수:** Possibly >= 30 if the universe is wide; path-dependent.
- **ETF vs 개별 주식:** single-stock (can apply to high-beta ETFs, but not written as an ETF book)

### Shapiro COT crowding + news-failure + weekly confirmation gate

- **id:** `cot-shapiro-contrarian`
- **스킬:** `cot-contrarian-detector`
- **함께 쓸 스킬:** `contrarian-setup-gate`, `news-reaction-failure-analyzer`, `technical-analyst`
- **파일:**
  - `skills/cot-contrarian-detector/SKILL.md`
  - `skills/cot-contrarian-detector/references/shapiro-methodology.md`
  - `skills/cot-contrarian-detector/references/cot-index-calculation.md`
  - `skills/contrarian-setup-gate/references/gate-decision-table.md`
  - `skills/news-reaction-failure-analyzer/references/news-failure-patterns.md`
- **규칙 요약:** Jason Shapiro-style contrarian pipeline: detect crowded speculative COT positioning, require a news-reaction failure, then weekly price confirmation, synthesized by contrarian-setup-gate into one action. This is a futures/positioning workflow more than a US equity/ETF stock screen.
- **자금 관리:** Gate produces an action, not a full heat/risk book for an equity portfolio.
- **손절:** Depends on the weekly confirmation / invalidation side of the pipeline, not a simple equity % stop in the detector intro.
- **보유 기간:** medium-term (weekly confirmation), but the traded instruments are typically futures
- **기계적으로 코딩 가능한가:** Pipeline is structured; not the first US stock/ETF backtest.
- **데이터:** COT/CFTC plus prices; cot skill inventory lists FMP. News-failure analyzer also FMP.
- **무료 데이터 백테스트:** partial at best (COT is public, but the full gate includes news reactions)
- **주의:** Off the US stock/ETF mandate unless applied carefully to index futures/ETFs with a frozen subset of rules.
- **매매 횟수:** Low (crowded COT extremes are infrequent); may fail >= 30.
- **ETF vs 개별 주식:** futures / maybe index ETFs as a proxy

### Druckenmiller-style investment philosophy / conviction matrix

- **id:** `stanley-druckenmiller`
- **스킬:** `stanley-druckenmiller-investment`
- **함께 쓸 스킬:** `macro-regime-detector`, `exposure-coach`
- **파일:**
  - `skills/stanley-druckenmiller-investment/SKILL.md`
  - `skills/stanley-druckenmiller-investment/references/investment-philosophy.md`
  - `skills/stanley-druckenmiller-investment/references/conviction_matrix.md`
- **규칙 요약:** Investment-philosophy and conviction-matrix guidance (concentrated, macro-aware). Not a mechanical entry/exit/rebalance recipe.
- **자금 관리:** Conviction-based concentration is discussed qualitatively; not a backtestable heat formula in isolation.
- **손절:** Thesis invalidation, not a coded stop table.
- **보유 기간:** medium to long (macro swings), discretionary
- **기계적으로 코딩 가능한가:** False
- **데이터:** free / no API key (research / web), but not a price rule set
- **무료 데이터 백테스트:** no (not mechanical)
- **주의:** Do not invent a Druckenmiller strategy from case studies.
- **매매 횟수:** n/a
- **ETF vs 개별 주식:** discretionary, either

### Macro regime detector (input to exposure-coach)

- **id:** `macro-regime-detector`
- **스킬:** `macro-regime-detector`
- **함께 쓸 스킬:** `exposure-coach`
- **파일:**
  - `skills/macro-regime-detector/SKILL.md`
  - `skills/macro-regime-detector/references/regime_detection_methodology.md`
- **규칙 요약:** Classifies macro regimes that exposure-coach later maps to ceilings. Not a standalone buy/sell system.
- **자금 관리:** Indirect, via exposure-coach.
- **손절:** None.
- **보유 기간:** medium to long regime
- **기계적으로 코딩 가능한가:** Regime rules are documented in the methodology; still an input skill.
- **데이터:** FMP (inventory).
- **무료 데이터 백테스트:** partial if a free subset of indicators is frozen and documented
- **주의:** Use as an input to shortlist #4 or exposure-coach, not a first standalone test.
- **매매 횟수:** Few regime changes.
- **ETF vs 개별 주식:** portfolio overlay

### Market top detector (distribution / deterioration score)

- **id:** `market-top-detector`
- **스킬:** `market-top-detector`
- **함께 쓸 스킬:** `ibd-distribution-day-monitor`, `exposure-coach`, `ftd-detector`
- **파일:**
  - `skills/market-top-detector/SKILL.md`
  - `skills/market-top-detector/references/market_top_methodology.md`
- **규칙 요약:** Scores topping / deterioration risk. Methodology notes a 'normal' healthy market around 10-20 and 'early warning' around 25-40 (skills/market-top-detector/references/market_top_methodology.md). Complements FTD (conflict rules: FTD confirmed but top score still 60+ -> conflicting evidence; sizing still unassessed). Does not by itself define a complete money-managed ETF book.
- **자금 관리:** Risk flag for exposure-coach (elevated/critical top risk cuts the ceiling). No standalone allocation table found as complete as the IBD TQQQ policy.
- **손절:** None complete.
- **보유 기간:** medium-term regime
- **기계적으로 코딩 가능한가:** Scoring is structured; treat as an overlay input.
- **데이터:** FMP (inventory).
- **무료 데이터 백테스트:** partial if the documented inputs are price/volume only; confirm against the methodology before coding
- **주의:** Secondary to shortlist #1 / #4.
- **매매 횟수:** Few if used as a binary top call.
- **ETF vs 개별 주식:** index / ETF overlay

### Finviz filter presets (generic screen runner)

- **id:** `finviz-screener`
- **스킬:** `finviz-screener`
- **파일:**
  - `skills/finviz-screener/SKILL.md`
  - `skills/finviz-screener/references/finviz_screener_filters.md`
- **규칙 요약:** A Finviz Elite screen runner / filter catalog, not one frozen trading strategy.
- **자금 관리:** None inherent.
- **손절:** None.
- **보유 기간:** n/a
- **기계적으로 코딩 가능한가:** Filters are explicit if a preset is chosen; no default complete strategy.
- **데이터:** Finviz Elite (paid) in typical use.
- **무료 데이터 백테스트:** no
- **주의:** A tool, not a strategy to import first.
- **매매 횟수:** n/a
- **ETF vs 개별 주식:** usually single-stock screens

### Institutional 13F flow tracker

- **id:** `institutional-flow-13f`
- **스킬:** `institutional-flow-tracker`
- **함께 쓸 스킬:** `canslim-screener`, `exposure-coach`
- **파일:**
  - `skills/institutional-flow-tracker/SKILL.md`
  - `skills/institutional-flow-tracker/references/13f_filings_guide.md`
  - `skills/institutional-flow-tracker/references/interpretation_framework.md`
- **규칙 요약:** Tracks 13F / institutional ownership changes as a confirmation input. 13Fs are lagged (about 45 days after quarter-end) and are not a complete trade plan.
- **자금 관리:** None complete.
- **손절:** None.
- **보유 기간:** long lag; not a swing trigger
- **기계적으로 코딩 가능한가:** False
- **데이터:** FMP (inventory).
- **무료 데이터 백테스트:** no (and lag/look-ahead must be handled carefully even with 13F data)
- **주의:** Easy to leak look-ahead if filing dates are ignored.
- **매매 횟수:** n/a
- **ETF vs 개별 주식:** single-stock confirmation

### Sector analyst / rotation notes

- **id:** `sector-analyst-rotation`
- **스킬:** `sector-analyst`
- **함께 쓸 스킬:** `theme-detector`, `exposure-coach`
- **파일:**
  - `skills/sector-analyst/SKILL.md`
  - `skills/sector-analyst/references/sector_rotation.md`
- **규칙 요약:** Sector leadership and rotation commentary. No frozen relative-momentum rebalance rule (e.g. no 'hold top 3 sectors, rebalance monthly') was found as a complete mechanical strategy in the sections reviewed.
- **자금 관리:** None complete.
- **손절:** None.
- **보유 기간:** medium-term (if used as rotation), but not specified as a coded book
- **기계적으로 코딩 가능한가:** False
- **데이터:** Inventory: free / no API key (skill-dependent sources).
- **무료 데이터 백테스트:** not as written — would require inventing a rotation rule, which this review must not do
- **주의:** A future dual-momentum / sector ETF rotation would be a user-defined strategy, not a pack import, unless a later read of sector_rotation.md is turned into cited numeric rules.
- **매매 횟수:** n/a
- **ETF vs 개별 주식:** sector ETFs would be the natural implementation, if rules were added later

### Uptrend participation analyzer (input)

- **id:** `uptrend-analyzer`
- **스킬:** `uptrend-analyzer`
- **함께 쓸 스킬:** `breadth-chart-analyst`, `exposure-coach`
- **파일:**
  - `skills/uptrend-analyzer/SKILL.md`
  - `skills/uptrend-analyzer/references/uptrend_methodology.md`
- **규칙 요약:** Measures the US market uptrend-stock ratio / participation used by breadth and exposure-coach (e.g. regime map cites participation >40%, 25-40%, <20%). Input skill.
- **자금 관리:** Indirect via exposure-coach / breadth-chart-analyst.
- **손절:** None.
- **보유 기간:** n/a (indicator)
- **기계적으로 코딩 가능한가:** As an indicator, yes; as a standalone strategy, no.
- **데이터:** Inventory: free / no API key (public uptrend dashboard CSVs in the breadth family).
- **무료 데이터 백테스트:** as an input to shortlist #4, yes
- **주의:** Do not treat the analyzer as a separate strategy from the breadth exposure system.
- **매매 횟수:** n/a
- **ETF vs 개별 주식:** market overlay

### Crypto regime analyzer (0-100 score)

- **id:** `crypto-regime`
- **스킬:** `crypto-regime-analyzer`
- **파일:**
  - `skills/crypto-regime-analyzer/SKILL.md`
  - `skills/crypto-regime-analyzer/references/crypto_regime_methodology.md`
- **규칙 요약:** Free CoinGecko + Binance funding composite 0-100 crypto regime score. Out of the US stock/ETF mandate.
- **자금 관리:** Regime score may imply risk-on/off for crypto, but it is out of scope here.
- **손절:** Not reviewed as a US equity stop system.
- **보유 기간:** n/a for this project
- **기계적으로 코딩 가능한가:** Likely yes for crypto, but out of scope.
- **데이터:** free public crypto data
- **무료 데이터 백테스트:** out of scope (not US stocks/ETFs)
- **주의:** Excluded from the shortlist because the request is US stocks and ETFs.
- **매매 횟수:** n/a
- **ETF vs 개별 주식:** crypto

### Options strategy advisor

- **id:** `options-strategy-advisor`
- **스킬:** `options-strategy-advisor`
- **파일:**
  - `skills/options-strategy-advisor/SKILL.md`
- **규칙 요약:** Advisor for choosing option structures. Not a single mechanical stock/ETF backtest recipe.
- **자금 관리:** Structure-dependent; not imported as a first equity strategy.
- **손절:** Structure-dependent.
- **보유 기간:** varies (often shorter than the preferred horizon)
- **기계적으로 코딩 가능한가:** Not one frozen strategy.
- **데이터:** FMP (inventory); options surfaces generally not free/yfinance-complete.
- **무료 데이터 백테스트:** no
- **주의:** Out of the first-wave stock/ETF cash backtests.
- **매매 횟수:** n/a
- **ETF vs 개별 주식:** options on stocks/ETFs

## 자금·리스크 관리 부품 (전략이 아니라 조합용)

### Position sizer (fixed-fractional / ATR / Kelly)

- **스킬:** `position-sizer`
- **파일:** `skills/position-sizer/SKILL.md`, `skills/position-sizer/references/sizing_methodologies.md`, `skills/position-sizer/scripts/position_sizer.py`
- **요약:** Three sizing methods for long stock trades: Fixed Fractional (default 1% of equity at risk), ATR-based stop at ATR x multiplier (default 2.0x), and Kelly (practice: half-Kelly). Shares = account_risk_dollars / (entry - stop). Optional caps: max position % and max sector %. Strictest constraint wins; whole shares floor by default.
- **자금 관리:** Default 1% risk per trade; never exceed 2% without exceptional reason (skills/position-sizer/SKILL.md Key Principles). Portfolio heat: total open risk should not exceed 6-8% of account equity. Optional --max-position-pct and --max-sector-pct. Half-Kelly in practice.
- **손절:** Requires a stop below entry (Mode A) or derives stop = entry - ATR x multiplier, rounded to cents (Mode B). Does not invent a stop methodology of its own beyond ATR distance.
- **보유 기간:** horizon-agnostic (sizes any setup that has entry/stop)
- **데이터:** none (prices/ATR supplied by caller); free / no API key
- **주의:** Not a standalone strategy. Combine with entry/exit rules.

### Account drawdown circuit breaker

- **스킬:** `drawdown-circuit-breaker`
- **파일:** `skills/drawdown-circuit-breaker/SKILL.md`, `skills/drawdown-circuit-breaker/references/circuit_breaker_framework.md`
- **요약:** Account-level gate on new trade risk from trader-memory-core realized P&L. Defaults: HALTED if daily realized loss reaches 2.0% of account (until next ET weekday); COOLDOWN after two consecutive losing terminal theses (24 hours); HALTED if week-to-date loss reaches 5.0% (until next Monday ET); HALTED if month-to-date loss reaches 8.0% (until first day of next ET month). COOLDOWN and HALTED block new entries; they do not automatically force exits.
- **자금 관리:** max_daily_loss_pct 2.0, weekly_drawdown_pct 5.0, monthly_drawdown_pct 8.0, losing_streak_n 2, cooldown_hours 24 (skills/drawdown-circuit-breaker/references/circuit_breaker_framework.md Default Rules).
- **손절:** None at the position level; this is an account halt/cooldown gate.
- **보유 기간:** horizon-agnostic overlay
- **데이터:** local trader-memory-core thesis YAML; no market API
- **주의:** Needs a realized-P&L ledger. EMPTY_STATE returns TRADING_ALLOWED.

### Exposure coach (regime-to-ceiling map)

- **스킬:** `exposure-coach`
- **파일:** `skills/exposure-coach/SKILL.md`, `skills/exposure-coach/references/regime_exposure_map.md`, `skills/exposure-coach/references/exposure_framework.md`
- **요약:** Maps a macro regime to a baseline equity-exposure ceiling and bias, then adjusts for breadth, top risk, and institutional flow. Baseline ceilings: Broadening 80-100%; Concentration 60-80%; Transitional 40-60%; Inflationary 50-70%; Contraction 10-30% with CASH_PRIORITY (skills/exposure-coach/references/regime_exposure_map.md). Within-regime adjustments include breadth divergence (-10% / +5%), low/elevated/critical top risk (+10% / -15% / force CASH_PRIORITY). Conflicting signals default to the more conservative posture. FTD quality has no ceiling adjustment of its own (5% weight in a composite only); ftd-detector market status is a later cap overlay, described as uncalibrated model choices.
- **자금 관리:** Whole-portfolio net exposure ceiling and growth/value/defensive bias; NEW_ENTRY_ALLOWED vs REDUCE_ONLY vs CASH_PRIORITY. Not share-level sizing (hand off to position-sizer).
- **손절:** None specified in the regime map itself.
- **보유 기간:** medium to long (regime overlays, not day trades)
- **데이터:** Skill inventory lists FMP. Inputs include RSP/SPY, uptrend participation, credit spreads, distribution days, institutional flow — mixed free (RSP/SPY, some breadth) and paid/other.
- **주의:** Framework/orchestrator more than a single standalone strategy. Documented caps are uncalibrated.

### Pre-trade discipline gate

- **스킬:** `pre-trade-discipline-gate`
- **파일:** `skills/pre-trade-discipline-gate/SKILL.md`, `skills/pre-trade-discipline-gate/references/discipline_gate_framework.md`
- **요약:** Checks whether a proposed trade follows the trader's approved rules before entry. Process control, not a market edge.
- **자금 관리:** Enforces whatever approved rules the trader has registered.
- **손절:** None inherent.
- **보유 기간:** n/a
- **데이터:** local approved-rules state; no market API
- **주의:** Not a strategy.

### Futures position sizer

- **스킬:** `futures-position-sizer`
- **파일:** `skills/futures-position-sizer/SKILL.md`, `skills/futures-position-sizer/references/sizing-methodology.md`
- **요약:** Contract-aware risk sizing for futures (not the US stock/ETF book).
- **자금 관리:** Risk-based contract count from stop distance and contract specs.
- **손절:** Requires a stop; does not define a market stop rule.
- **보유 기간:** horizon-agnostic
- **데이터:** free / no API key (specs + prices supplied)
- **주의:** Out of primary scope (futures, not stocks/ETFs).

### Strategic asset allocation + rebalancing policy

- **스킬:** `portfolio-manager`
- **파일:** `skills/portfolio-manager/SKILL.md`, `skills/portfolio-manager/references/target-allocations.md`, `skills/portfolio-manager/references/rebalancing-strategies.md`, `skills/portfolio-manager/references/asset-allocation.md`
- **요약:** Risk-profile target books (not a security-selection edge). Examples from skills/portfolio-manager/references/target-allocations.md: Conservative equities 30% / FI 55% / cash 10%; Moderate equities 60% (US 42 / intl developed 12 / EM 6), FI 32%, cash 5%, optional alts 3%; Growth equities 80% / FI 15%; Aggressive equities 95%. Rebalancing (skills/portfolio-manager/references/rebalancing-strategies.md): calendar (quarterly), threshold (absolute 5 percentage points, e.g. 60% stocks rebalance if <55% or >65%), hybrid (check on schedule, trade only if drift > 5%), cash-flow, or gradual. Immediate rebalance if any position >15% or any sector >35%.
- **자금 관리:** Whole-portfolio target weights, 5pp drift bands, 15% single-name and 35% sector hard caps.
- **손절:** None (strategic allocation, not trade stops).
- **보유 기간:** long-term accumulation / strategic asset allocation (years)
- **데이터:** prices of the chosen ETFs only (yfinance sufficient); skill itself is offline/local holdings
- **주의:** Useful as a buy-and-hold/rebalance baseline, not as a skill-defined trading edge.

## 전략이 아닌 스킬 (방법론·도구·메타)

아래는 유용할 수 있지만, 가져와서 바로 백테스트할 **매매 규칙 세트는 아닙니다.**

- `backtest-expert`: How to stress-test a strategy (costs, OOS, parameter stability, >=30 trades, scoring). Not a trading system.
- `manifoldbt-backtester`: Backtest runner + strategy_spec format; no pack-default alpha strategy.
- `mt5-robot-tester`: MT5 robot testing harness.
- `us-stock-analysis`: General US stock analysis workflow, not a frozen rule set.
- `technical-analyst`: TA framework / checklists, not one strategy.
- `trade-hypothesis-ideator`: Idea generation.
- `edge-candidate-agent`: Edge research pipeline (idea to ticket), not a defined market system.
- `edge-concept-synthesizer`: Same pipeline.
- `edge-hint-extractor`: Same pipeline.
- `edge-pipeline-orchestrator`: Same pipeline.
- `edge-signal-aggregator`: Same pipeline.
- `edge-strategy-designer`: Turns concepts into draft variants; no preset production strategy.
- `edge-strategy-reviewer`: Reviews drafts.
- `strategy-pivot-designer`: Redesign helper.
- `residual-edge-analyzer`: Analyzes leftover edge in existing results.
- `trader-memory-core`: Journal / thesis state.
- `weekly-performance-digest`: Performance reporting.
- `trade-performance-coach`: Coaching on closed trades.
- `signal-postmortem`: After-the-fact review.
- `pre-trade-discipline-gate`: Process gate (also listed under components).
- `skill-designer`: Meta: author skills.
- `skill-idea-miner`: Meta.
- `skill-integration-tester`: Meta.
- `dual-axis-skill-reviewer`: Meta.
- `trading-skills-navigator`: Router / recommender.
- `data-quality-checker`: Document QA.
- `earnings-calendar`: Calendar fetch.
- `economic-calendar-fetcher`: Calendar fetch.
- `fxmacrodata-calendar`: Calendar fetch.
- `market-news-analyst`: News analysis.
- `theme-detector`: Theme/ETF catalog helper; not a rotation rule.
- `market-environment-analysis`: Qualitative environment notes.
- `scenario-analyzer`: Scenario thinking.
- `downtrend-duration-analyzer`: Descriptive histograms of past declines, not a trade plan.
- `kanchi-dividend-review-monitor`: Review/monitor companion to the SOP, not a separate strategy.
- `kanchi-dividend-us-tax-accounting`: Tax/accounting, not a strategy.
- `stockbee-setup-fluency-trainer`: Training / model book, not a live strategy.
- `breakout-trade-planner`: Listed as the money-management companion to VCP, not a separate entry universe.

## 범위 밖·주의

- 지금 돌아가고 있거나 이미 있는 SPY 200일선 아래 채권 교체 전략은 이 스킬 팩에 정의된 전략이 아닙니다. `spy_200*` 파일은 이 조사에서 건드리지 않았습니다.
- 스킬 구현이 FMP를 쓰더라도, 규칙이 가격·거래량만 쓰면 yfinance로 바꿔 백테스트할 수 있다고 적었습니다. 그 경우에도 유니버스는 사전 고정하고, 현재 구성 종목을 과거로 그대로 쓰면 생존 편향이 생깁니다.
- `backtest-expert`의 30건 규칙은 희귀한 국면 신호(FTD, 브레드스 200일 고점)만 쓰면 깨지기 쉽습니다. 노출 비율을 여러 단계로 조절하는 쪽이 표본이 더 나을 수 있지만, 그건 '거래 건수' 정의에 달려 있습니다.

