"""매일 신호를 기록하고, 1일·1주·1개월·3개월이 지난 기록을 실제 주가로 채점합니다.

사용법: python track.py 기록파일.csv
GitHub Actions(.github/workflows/track.yml)가 평일 장이 끝난 뒤 실행하고, 결과는 records 가지에 저장합니다.
산 가격이나 투자 금액 같은 개인 정보는 다루지 않습니다.
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from engine import (PERIODS, add_ratios, analyze, daily_candles, decide, financial_score, market_of, yahoo_financials)

KOREA = """005930 000660 005380 000270 068270 035420 035720 005490 051910 006400 012330 105560 055550 086790 028260
032830 066570 017670 030200 033780 015760 012450 034020 011200 003490 090430 009150 036570 010130 009540
004370 097950 271560 139480 128940 042700 000720 010950 011170 018260 086280 079550 064350 241560 326030
316140 024110 000810 021240 161390""".split()
KOSDAQ = "247540 086520 196170 035900 041510 214150 145020 240810 058470 263750".split()
AMERICA = """AAPL MSFT NVDA TSLA GOOGL AMZN META NFLX AMD INTC AVGO KO SBUX DIS LLY COST NKE WMT QCOM MU
JPM BAC XOM CVX PFE JNJ PG BA CAT MCD ABT GILD LRCX TMO UPS CMCSA MRK HON SCHW FDX""".split()
TICKERS = [c + ".KS" for c in KOREA] + [c + ".KQ" for c in KOSDAQ] + AMERICA
GRADES = [f"r{i}" for i in range(4)]                 # 1일, 1주, 1개월, 3개월 수익률(%)
COLUMNS = ["date", "market", "ticker", "signal", "price", *GRADES]


def today_signal(ticker):
    """(종목, 일봉, 오늘 신호). 재무를 못 받으면 신호는 None."""
    for wait in (0, 3):
        time.sleep(wait)
        try:
            d = daily_candles(ticker)
            break
        except Exception:
            d = None
    if d is None or len(d) < 130:
        return ticker, None, None
    signal = None
    try:
        fin = add_ratios(yahoo_financials(ticker))
        score, _ = financial_score(fin["ratios"], fin["financial_sector"])
        signal = decide(market_of(ticker), score, analyze(d))
    except Exception:
        pass
    return ticker, d, signal if signal in ("buy", "wait", "avoid") else None


def grade(log, candles):
    """지난 기록에 실제 수익률을 채운다. 액면분할이 있어도 맞도록 지금 받은 일봉끼리만 견준다."""
    for i, row in log.iterrows():
        d = candles.get(row["ticker"])
        day = pd.Timestamp(row["date"])
        if d is None or day not in d.index:
            continue
        at = d.index.get_loc(day)
        for name, (_, days) in zip(GRADES, PERIODS[row["market"]]):
            if pd.isna(row[name]) and at + days < len(d):
                log.at[i, name] = round((d["Close"].iloc[at + days] / d["Close"].iloc[at] - 1) * 100, 2)
    return log


def update(path, tickers=TICKERS):
    path = Path(path)
    log = pd.read_csv(path, dtype={"ticker": str}) if path.exists() else pd.DataFrame(columns=COLUMNS)
    log[GRADES] = log[GRADES].astype(float)
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(today_signal, tickers))
    candles = {t: d for t, d, _ in got if d is not None}
    new = [{"date": f"{d.index[-1]:%Y-%m-%d}", "market": market_of(t), "ticker": t, "signal": s,
            "price": float(d["Close"].iloc[-1])} for t, d, s in got if s]
    if len(new) < len(tickers) * 0.5:                # 자료가 많이 막힌 날은 반쪽짜리 기록을 남기지 않는다
        raise SystemExit(f"신호를 {len(new)}/{len(tickers)}개만 받아 저장하지 않았습니다.")
    log = pd.concat([log, pd.DataFrame(new)], ignore_index=True) if len(log) else pd.DataFrame(new).reindex(columns=COLUMNS)
    log = log.drop_duplicates(["date", "ticker"], keep="first")[COLUMNS].reset_index(drop=True)
    log[GRADES] = log[GRADES].astype(float)
    log = grade(log, candles)
    path.parent.mkdir(parents=True, exist_ok=True)
    log.to_csv(path, index=False)
    print(f"오늘 {len(new)}개, 전체 {len(log)}개, 채점 {[int(log[g].notna().sum()) for g in GRADES]}")


if __name__ == "__main__":
    update(sys.argv[1] if len(sys.argv) > 1 else "records/track.csv")
