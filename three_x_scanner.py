"""Independent scanner for 3x ETPs. Ranking is descriptive, not a validated forecast."""
from __future__ import annotations
import pandas as pd

def score_instrument(frame, instrument):
    if frame is None or len(frame)<30: return None
    df=frame.copy().sort_index()
    close=pd.to_numeric(df["Close"],errors="coerce").dropna()
    high=pd.to_numeric(df["High"],errors="coerce").reindex(close.index)
    low=pd.to_numeric(df["Low"],errors="coerce").reindex(close.index)
    if len(close)<30 or close.iloc[-1]<=0: return None
    ema8=close.ewm(span=8,adjust=False).mean()
    ema21=close.ewm(span=21,adjust=False).mean()
    roc={n:float(close.iloc[-1]/close.iloc[-n-1]-1)*100 for n in (5,10,20)}
    prev=close.shift(1)
    tr=pd.concat([high-low,(high-prev).abs(),(low-prev).abs()],axis=1).max(axis=1)
    atr=float(tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean().iloc[-1])
    last=float(close.iloc[-1])
    atr_pct=atr/last*100
    aligned=last>float(ema8.iloc[-1])>float(ema21.iloc[-1])
    positive=all(roc[n]>0 for n in (5,10,20))
    negative=all(roc[n]<0 for n in (5,10,20))
    momentum=.25*roc[5]+.35*roc[10]+.40*roc[20]
    score=momentum-.10*atr_pct
    status="BUY_CANDIDATE" if aligned and positive else ("WEAK/AVOID" if negative and last<float(ema21.iloc[-1]) else "WATCH")
    return {"symbol":instrument.get("yahoo") or instrument.get("id"),"name":instrument.get("name"),
      "provider":instrument.get("provider"),"classification":instrument.get("classification"),
      "direction":"SHORT_ETP" if instrument.get("short") else "LONG_ETP","commodity":bool(instrument.get("commodity")),
      "as_of":str(pd.Timestamp(close.index[-1]).date()),"close":round(last,6),
      "roc5_pct":round(roc[5],3),"roc10_pct":round(roc[10],3),"roc20_pct":round(roc[20],3),
      "atr14_pct":round(atr_pct,3),"ema8":round(float(ema8.iloc[-1]),6),"ema21":round(float(ema21.iloc[-1]),6),
      "score":round(score,3),"status":status,"initial_stop_2atr":round(last-2*atr,6) if atr>0 else None}

def build_report(records, generated_utc, expected_date, observed_date):
    valid=[x for x in records if x]
    groups={}
    for direction in ("LONG_ETP","SHORT_ETP"):
        group=sorted([x for x in valid if x["direction"]==direction],key=lambda x:x["score"],reverse=True)
        for i,x in enumerate(group,1): x["rank"]=i
        groups[direction]={"count":len(group),"buy_candidates":[x for x in group if x["status"]=="BUY_CANDIDATE"][:10],"top10":group[:10]}
    return {"generated_utc":generated_utc,"expected_market_date":expected_date,"observed_market_date":observed_date,
      "data_freshness":"OK" if observed_date and observed_date>=expected_date else "STALE_OR_HOLIDAY",
      "method":"ROC 5/10/20 weighted 25/35/40; EMA8>EMA21 and close>EMA8 confirmation; ATR14 volatility penalty 0.10x. Ranking only, not validated.",
      "universe_3x":len(valid),"long_etp":groups["LONG_ETP"]["count"],"short_etp":groups["SHORT_ETP"]["count"],"groups":groups}
