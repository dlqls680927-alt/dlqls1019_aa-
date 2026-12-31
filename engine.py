"""신호 계산. 앱(app.py)과 매일 채점하는 프로그램(track.py)이 똑같은 규칙을 쓰도록 한곳에 모았습니다.

과거 자료로 잰 숫자(STATS 등)는 규칙을 만들 때 쓰지 않은 종목에서 나온 값입니다.
국내 91종목, 미국 65종목, 2023년 봄~2026년 말. 코인은 10종목 전체 값이며 통하는 규칙을 찾지 못했습니다.
"""
import math
import re
import time

import numpy as np
import pandas as pd
import requests
import yfinance as yf

UA = {"User-Agent": "Mozilla/5.0 (compatible; StockSimulator/1.0)"}
OHLCV = ["Open", "High", "Low", "Close", "Volume"]
SIGNALS = {"buy": "살 만함", "wait": "지켜보기", "avoid": "사지 않기", "none": "신호 없음"}
PERIODS = {"K": [("1일", 1), ("1주", 5), ("1개월", 21), ("3개월", 63)],
           "U": [("1일", 1), ("1주", 5), ("1개월", 21), ("3개월", 63)],
           "C": [("1일", 1), ("1주", 7), ("1개월", 30), ("3개월", 90)]}
# 기간마다 (오른 비율 %, 변동성으로 나눈 하위 10%, 가운데, 상위 10%)
STATS = {
    "K": {"all": [(47, -1.11, -.03, 1.17), (48, -1.15, -.03, 1.21), (48, -1.15, -.05, 1.27), (48, -1.06, -.04, 1.34)],
          "buy": [(47, -1.16, -.04, 1.31), (48, -1.20, -.05, 1.31), (47, -1.14, -.06, 1.38), (51, -1.00, .01, 1.34)],
          "wait": [(47, -1.09, -.02, 1.15), (49, -1.13, -.02, 1.20), (49, -1.13, -.02, 1.27), (49, -1.07, -.02, 1.34)],
          "avoid": [(46, -1.11, -.03, 1.13), (47, -1.16, -.06, 1.18), (45, -1.19, -.09, 1.20), (45, -1.06, -.10, 1.33)]},
    "U": {"all": [(52, -1.14, .03, 1.15), (53, -1.20, .07, 1.25), (54, -1.22, .11, 1.34), (57, -1.12, .17, 1.41)],
          "buy": [(54, -1.25, .06, 1.35), (59, -1.08, .22, 1.43), (57, -1.05, .20, 1.58), (63, -1.01, .36, 1.75)],
          "wait": [(52, -1.13, .03, 1.15), (53, -1.20, .07, 1.24), (54, -1.22, .10, 1.34), (57, -1.12, .17, 1.40)]},
    "C": {"all": [(47, -1.05, -.01, 1.10), (47, -1.15, -.05, 1.25), (47, -1.31, -.06, 1.54), (50, -1.32, 0, 1.77)]},
}
PATTERNS = {   # 뜻
    "강세 깃발": "크게 오른 뒤 폭이 좁아지며 쉬는 모양", "강세 플래그": "크게 오른 뒤 비스듬히 내리며 쉬는 모양",
    "상승 가리비": "둥글게 내렸다가 둥글게 올라온 모양", "컵앤핸들": "둥근 컵 뒤에 짧은 손잡이가 붙은 모양",
    "강세 드래곤": "비슷한 바닥을 두 번 찍은 모양", "하락 쐐기": "내리면서 폭이 점점 좁아지는 모양",
    "강세 전환": "내리막의 마지막 고점을 다시 넘는 모양", "역헤드앤숄더": "가운데가 가장 깊은 바닥 세 개",
}


def num(x):
    """숫자로 바꾸고, 안 되면 None."""
    try:
        v = float(str(x).replace(",", ""))
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def market_of(ticker):
    return "K" if ticker.endswith((".KS", ".KQ")) else "C" if re.fullmatch(r"[A-Z0-9]+-(KRW|USD)", ticker) else "U"


# ───────────────────────── 일봉 ─────────────────────────
def clean_prices(df):
    df = df[["Open", "High", "Low", "Close", "Volume"]].apply(pd.to_numeric, errors="coerce")
    df.index = pd.DatetimeIndex([pd.Timestamp(i).tz_localize(None).normalize() for i in df.index])
    df = df[df["Close"] > 0]
    return df[~df.index.duplicated(keep="last")].sort_index()


def naver_daily(code, count=1300):
    r = requests.get("https://fchart.stock.naver.com/sise.nhn", headers=UA, timeout=12,
                     params={"symbol": code, "timeframe": "day", "count": count, "requestType": 0})
    r.raise_for_status()
    rows = [x.split("|") for x in re.findall(r'data="([^"]+)"', r.text)]
    rows = [x for x in rows if len(x) >= 6]
    if not rows:
        raise ValueError("시세 없음")
    return pd.DataFrame([x[1:6] for x in rows], columns=OHLCV, index=pd.to_datetime([x[0] for x in rows], format="%Y%m%d"))


def upbit_daily(symbol, pages=5):
    """업비트 일봉을 200일씩 이어 받는다."""
    out, to = [], None
    for _ in range(pages):
        r = requests.get("https://api.upbit.com/v1/candles/days", headers=UA, timeout=10,
                         params={"market": f"KRW-{symbol}", "count": 200, **({"to": to} if to else {})})
        r.raise_for_status()
        rows = r.json()
        out += rows
        if len(rows) < 200:
            break
        to = rows[-1]["candle_date_time_utc"] + "Z"
        time.sleep(0.12)
    return pd.DataFrame([[c["opening_price"], c["high_price"], c["low_price"], c["trade_price"],
                          c["candle_acc_trade_volume"]] for c in out], columns=OHLCV,
                        index=pd.to_datetime([c["candle_date_time_utc"] for c in out]))


def daily_candles(ticker):
    """실제 차트와 같은 일봉. 배당은 조정하지 않고 액면분할만 반영된 값이다."""
    if market_of(ticker) == "K":
        raw = naver_daily(ticker.split(".")[0])
    elif ticker.endswith("-KRW"):
        raw = upbit_daily(ticker[:-4])
    else:
        raw = yf.Ticker(ticker).history(period="5y", auto_adjust=False)
    d = clean_prices(raw).astype(float)
    d = d[(d[["Open", "High", "Low"]] > 0).all(axis=1)]      # 거래가 멈춘 날은 시가가 0으로 온다
    if len(d) < 2:
        raise ValueError("일봉 없음")
    return d


# ───────────────────────── 재무 ─────────────────────────
def row_of(df, *names):
    for n in names:
        if df is not None and n in df.index:
            return df.loc[n]
    return pd.Series(dtype=float)


def yahoo_financials(ticker):
    tk = yf.Ticker(ticker)
    try:
        info = tk.info or {}
    except Exception:
        info = {}
    try:
        inc, bal = tk.income_stmt, tk.balance_sheet
    except Exception:
        inc, bal = None, None
    lines = {
        "매출액": row_of(inc, "Total Revenue", "Operating Revenue"),
        "영업이익": row_of(inc, "Operating Income", "EBIT"),
        "순이익": row_of(inc, "Net Income Common Stockholders", "Net Income"),
        "부채총계": row_of(bal, "Total Liabilities Net Minority Interest"),
        "자본총계": row_of(bal, "Stockholders Equity", "Common Stock Equity"),
    }
    years = sorted({pd.Timestamp(d).year for s in lines.values() for d in s.dropna().index}, reverse=True)[:3]
    table = {}
    for y in years:
        table[y] = {k: next((num(v) for d, v in s.items() if pd.Timestamp(d).year == y and num(v) is not None), None)
                    for k, s in lines.items()}
    ratios = {"PER": num(info.get("trailingPE")), "PBR": num(info.get("priceToBook"))}
    return {"table": table, "ratios": ratios, "currency": info.get("financialCurrency") or info.get("currency"),
            "financial_sector": info.get("sector") == "Financial Services"}


def add_ratios(fin):
    """표에서 비율을 계산해 넣는다."""
    r, t = fin["ratios"], fin["table"]
    years = sorted(t, reverse=True)
    if years:
        now, prev = t[years[0]], t.get(years[0] - 1, {})

        def ratio(a, b):
            return a / b * 100 if a is not None and b is not None and b > 0 else None
        r["ROE"] = ratio(now.get("순이익"), now.get("자본총계"))
        r["영업이익률"] = ratio(now.get("영업이익"), now.get("매출액"))
        r["부채비율"] = ratio(now.get("부채총계"), now.get("자본총계"))
        growth = ratio(now.get("매출액"), prev.get("매출액"))
        r["매출성장률"] = growth - 100 if growth is not None else None
    if not any(v is not None for v in r.values()):
        raise ValueError("재무 자료 없음")
    return fin


def financial_score(r, financial_sector=False):
    """지표마다 -1~+1로 바꿔 평균. 기준점은 일반적인 눈금이며 업종별 차이는 반영하지 않는다."""
    rules = {
        "ROE": lambda v: math.tanh((v - 8) / 10),
        "영업이익률": lambda v: math.tanh((v - 7) / 12),
        "매출성장률": lambda v: math.tanh((v - 3) / 15),
        "부채비율": lambda v: math.tanh((120 - v) / 100),
        "PER": lambda v: math.tanh((18 - v) / 15) if v > 0 else -0.5,
        "PBR": lambda v: math.tanh((2 - v) / 3),
    }
    if financial_sector:             # 은행·보험은 예금과 보험부채 때문에 부채비율이 원래 높다
        rules.pop("부채비율")
    parts = {k: f(r[k]) for k, f in rules.items() if r.get(k) is not None}
    return (float(np.mean(list(parts.values()))) if parts else None), parts


# ───────────────────────── 차트 분석 ─────────────────────────
def candle_vol(close):
    """하루 변동성. 최근 30일과 120일을 반씩 본다."""
    r = np.log(close).diff().dropna()
    return float(np.clip(0.5 * r.ewm(span=30).std().iloc[-1] + 0.5 * r.tail(120).std(), 0.0005, 0.25))


def analyze(d):
    """마지막 봉 기준 추세, 과매도, 거래량. 자료가 모자란 항목은 None."""
    c, v, n = d["Close"], d["Volume"], len(d)
    ma = {k: float(c.tail(k).mean()) if n >= k else None for k in (5, 20, 60, 120)}
    g = c.diff()
    gain = g.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean().iloc[-1]
    loss = (-g.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean().iloc[-1]
    rsi = 50.0 if gain + loss == 0 else float(100 * gain / (gain + loss))
    p = float(c.iloc[-1])
    over = []
    if n >= 60:
        if rsi < 30:
            over.append(f"RSI {rsi:.0f} (30 아래)")
        if p <= c.tail(60).min():
            over.append("60일 중 가장 낮은 종가")
        if p < ma[20] - 2 * float(c.tail(20).std()):
            over.append("볼린저 밴드 아래로 벗어남")
        if p / c.iloc[-22] - 1 < -0.15:
            over.append(f"한 달 새 {(p / c.iloc[-22] - 1) * 100:.0f}%")
    half = p / float(c.iloc[-121]) - 1 if n > 120 else None
    before = float(v.iloc[-21:-1].mean()) if n > 21 else 0
    return {"ma": ma, "rsi": rsi, "over": over, "half": half, "vol_ratio": float(v.iloc[-1]) / before if before > 0 else None,
            "up": bool(half is not None and half > 0.1 and p > ma[60]),
            "down": bool(half is not None and half < -0.1 and p < ma[60])}


def decide(market, fin_score, a):
    """매수 신호. 뉴스·시장·패턴은 과거에 도움이 되지 않아 넣지 않는다."""
    if market == "C":
        return "none"
    if fin_score is None or a is None:
        return "none"
    oversold = len(a["over"]) >= 2
    if market == "K":
        if fin_score <= -0.2:
            return "avoid"
        return "buy" if fin_score >= 0 and (oversold or a["up"]) else "wait"
    return "buy" if fin_score >= 0 and oversold else "wait"


def stop_gap(vol):
    """손절까지의 거리(비율). 열흘치 흔들림의 두 배, 최대 25%."""
    return min(0.25, 2 * vol * math.sqrt(10))


def outlook(market, signal, price, vol):
    """기간별 예상 주가. 같은 신호가 나온 새 종목들이 실제로 움직인 폭을 이 종목의 변동성에 맞춘다."""
    rows = STATS[market].get(signal) or STATS[market]["all"]
    return [{"name": name, "days": h, "up": up, "base": STATS[market]["all"][i][0],
             **{k: price * math.exp(z * vol * math.sqrt(h)) for k, z in (("low", lo), ("mid", mid), ("high", hi))}}
            for i, ((name, h), (up, lo, mid, hi)) in enumerate(zip(PERIODS[market], rows))]


# ───────────────────────── 여덟 가지 패턴 ─────────────────────────
def zigzag(c,thr):
    """(자리, 가격, 고점+1/저점-1, 확인된 날)"""
    P=[]; hi=lo=0; d=0
    for t in range(1,len(c)):
        if d>=0 and c[t]>c[hi]: hi=t
        if d<=0 and c[t]<c[lo]: lo=t
        if d>=0 and c[t]<c[hi]*(1-thr[t]): P.append((hi,c[hi],1,t)); d=-1; lo=t
        elif d<=0 and c[t]>c[lo]*(1+thr[t]): P.append((lo,c[lo],-1,t)); d=1; hi=t
    return P
def line(a,b,t): return a[1]+(b[1]-a[1])*(t-a[0])/(b[0]-a[0])
def setups(c,sig,P,t):
    """t일 아침 기준 {이름:(돌파선, 무효가, 높이, 시작자리)}. P는 t-1일까지 확인된 꺾임점."""
    o={}; s=sig[t-1]
    if len(P)>=4 and P[-1][2]==-1:
        H0,L1,H1,L2=P[-4:]
        if 12<=t-H0[0]<=130 and t-L2[0]<=40:
            if abs(L1[1]/L2[1]-1)<.035 and H1[1]/max(L1[1],L2[1])-1>.05 and H0[1]>=H1[1]*.99 and L2[0]-L1[0]>=8:
                b=min(L1[1],L2[1]); o["강세 드래곤"]=(H1[1],b,H1[1]-b,L1[0])
            if H1[1]<H0[1]*.98 and L2[1]<L1[1]*.98: o["강세 전환"]=(H1[1],L2[1],H1[1]-L2[1],H0[0])
            u=(H1[1]-H0[1])/(H1[0]-H0[0]); l=(L2[1]-L1[1])/(L2[0]-L1[0]); w0=H0[1]-line(L1,L2,H0[0]); w1=line(H0,H1,t)-line(L1,L2,t)
            if u<0 and u<l and 0<w1<.65*w0: o["하락 쐐기"]=(line(H0,H1,t),min(L2[1],L1[1]),w0,H0[0])
    if len(P)>=6 and P[-1][2]==-1:
        H0,L1,H1,L2,H2,L3=P[-6:]
        if 20<=t-L1[0]<=160 and t-L3[0]<=40 and L2[1]<min(L1[1],L3[1])*.97 and abs(L1[1]/L3[1]-1)<.08 and abs(H1[1]/H2[1]-1)<.08 and H0[1]>max(H1[1],H2[1]):
            o["역헤드앤숄더"]=(line(H1,H2,t),L3[1],(H1[1]+H2[1])/2-L2[1],L1[0])
    if t>45:
        p=t-25+int(np.argmax(c[t-25:t-4])); q=c[max(0,p-20):p+1]; b=q.min(); pole=c[p]-b; n=t-1-p
        if n>=5 and pole/b>=max(.12,3.5*s*np.sqrt(len(q))/2.2) and c[p+1:t].max()<=c[p]:
            w=c[p:t]
            h=len(w)//2; ru=(w[h:].max()-w[:h].max())/h; rl=(w[h:].min()-w[:h].min())/h
            if c[p]-w.min()<=.5*pole and ru<0:
                hp=h+int(np.argmax(w[h:])); lv=w[0]+(w[hp]-w[0])/hp*len(w) if hp else w[0]
                o["강세 깃발" if rl>0 else "강세 플래그"]=(lv,w.min(),pole,p-len(q)+1)
    for L in (40,70,110):
        if t<=L+5: continue
        w=c[t-L:t]; k=int(np.argmax(w[:L//4])); rim=w[k]; v=w[k:]; lo=v.min(); dep=1-lo/rim
        if not .10<=dep<=.40: continue
        i=int(np.argmin(v)); m=len(v)
        if not .3*m<=i<=.75*m: continue
        x=np.linspace(-1,1,m); f=np.polyfit(x,v,2); r2=1-((v-np.polyval(f,x))**2).sum()/((v-v.mean())**2).sum()
        if f[0]>0 and r2>.72 and v[i+1:].max()<rim*1.0 and "상승 가리비" not in o: o["상승 가리비"]=(rim,lo+(rim-lo)*.5,rim-lo,t-m)
        rr=i+int(np.argmax(v[i:])); hd=v[rr:]
        if m>=35 and 5<=len(hd)-1<=.35*m and v[rr]>=rim*.95 and v[rr]<=rim*1.04 and .15*(rim-lo)<=v[rr]-hd.min()<=.5*(rim-lo) and "컵앤핸들" not in o:
            o["컵앤핸들"]=(v[rr],hd.min(),rim-lo,t-m)
    return {k:v for k,v in o.items() if v[0]>0 and c[t-1]<=v[0]}
def prep(c):
    r=np.diff(np.log(c),prepend=np.log(c[0])); n=len(c); cs=np.cumsum(np.insert(r*r,0,0)); sig=np.array([np.sqrt((cs[t+1]-cs[max(0,t-39)])/min(t+1,40)) for t in range(n)])
    return sig,np.clip(2.2*sig,.025,.15)


def find_patterns(d, near=0.08):
    """최근 5봉 안에 돌파한 패턴과, 만들어지는 중이라 돌파선이 가까운 패턴."""
    d = d.tail(400)
    c, v = d["Close"].to_numpy(float), d["Volume"].to_numpy(float)
    n = len(c)
    if n < 60:
        return []
    sig, thr = prep(c)
    turns, out = zigzag(c, thr), {}
    for t in range(n - 5, n + 1):                 # t == n 은 내일 돌파할 수 있는 모양
        known = [p for p in turns if p[3] < t][-6:]
        for name, (level, invalid, height, start) in setups(c, sig, known, t).items():
            base = {"name": name, "level": float(level), "invalid": float(invalid), "target": float(level + height), "start": d.index[start]}
            if t < n and level < c[t] < level * 1.12:
                ratio = v[t] / max(v[t - 20:t].mean(), 1e-9)
                past = c[t] / c[max(0, t - 120)] - 1
                if c[-1] > invalid:
                    out[name] = {**base, "done": True, "when": d.index[t], "last": t == n - 1, "volume": float(ratio),
                                 "trend": float(past), "held": bool(c[-1] > level)}
            elif t == n and name not in out and level / c[-1] - 1 <= near:
                out[name] = {**base, "done": False}
    return sorted(out.values(), key=lambda p: (not p["done"], p["level"] / c[-1]))
