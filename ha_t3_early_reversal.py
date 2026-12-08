#!/usr/bin/env python3
"""HA + T3 early-reversal filter study. Research only; never places orders."""
from __future__ import annotations
import json, warnings
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf

ROOT=Path(__file__).resolve().parent
OUT=ROOT/"reports"
UNIVERSE={"QQQ":"Nasdaq 100","XLK":"Technology","SMH":"Semiconductors","GLD":"Gold",
          "^GDAXI":"DAX","FEZ":"Euro Stoxx 50","NVDA":"Nvidia","MSFT":"Microsoft",
          "AMZN":"Amazon","AVGO":"Broadcom"}
COSTS=(30,50)
HORIZONS=(3,5,10)
ATR_N=14
T3_N=8
V=0.7
# Fixed ex-ante distance bands in ATR units; no parameter fitting on OOS.
BANDS={"early_near_t3":{"low":-1.25,"high":0.35},
       "near_t3":{"low":-0.75,"high":0.75},
       "not_extended":{"low":-1.50,"high":1.00}}

def ema(s,n): return s.ewm(span=n,adjust=False,min_periods=n).mean()

def enrich(frame):
    d=frame.copy()
    ha_c=(d.Open+d.High+d.Low+d.Close)/4
    ha_o=pd.Series(index=d.index,dtype=float)
    if len(d):
        ha_o.iloc[0]=(d.Open.iloc[0]+d.Close.iloc[0])/2
        for i in range(1,len(d)): ha_o.iloc[i]=(ha_o.iloc[i-1]+ha_c.iloc[i-1])/2
    d["HA_CLOSE"],d["HA_GREEN"]=ha_c,ha_c>ha_o
    e=[ha_c]
    for _ in range(6): e.append(ema(e[-1],T3_N))
    c1=-(V**3); c2=3*V**2+3*V**3; c3=-6*V**2-3*V-3*V**3; c4=1+3*V+3*V**2+V**3
    d["T3"]=c1*e[6]+c2*e[5]+c3*e[4]+c4*e[3]
    slope=d.T3.diff(); accel=slope.diff()
    d["T3_SLOPE"],d["T3_ACCEL"]=slope,accel
    tr=pd.concat([d.High-d.Low,(d.High-d.Close.shift()).abs(),(d.Low-d.Close.shift()).abs()],axis=1).max(axis=1)
    d["ATR"]=tr.ewm(alpha=1/ATR_N,adjust=False,min_periods=ATR_N).mean()
    d["DIST_ATR"]=(ha_c-d.T3)/d.ATR
    d["EARLY_ACCEL"]=(accel>0)&(accel.shift(1)<=0)&(slope<=0)&d.HA_GREEN&(ha_c>ha_c.shift())
    return d

def summarize(signal,d,h,cost_bps,allowed=None):
    # Signal at close; enter next open, exit at close after h bars.
    fwd=d.Close.shift(-h)/d.Open.shift(-1)-1
    future_high=d.High.shift(-1).rolling(h,min_periods=h).max().shift(-(h-1))
    future_low=d.Low.shift(-1).rolling(h,min_periods=h).min().shift(-(h-1))
    mfe=future_high/d.Open.shift(-1)-1
    mae=future_low/d.Open.shift(-1)-1
    split=int(len(d)*0.60); idx=[]; next_i=split
    s=signal.fillna(False).to_numpy()
    permit=np.ones(len(d),dtype=bool) if allowed is None else pd.Series(allowed,index=d.index).fillna(False).to_numpy(dtype=bool)
    for i in range(split,len(d)-h-1):
        if s[i] and permit[i] and np.isfinite(fwd.iloc[i]) and i>=next_i:
            idx.append(i); next_i=i+h
    split=int(len(d)*0.60)
    base_idx=[i for i in range(split,len(d)-h-1,h) if permit[i] and np.isfinite(fwd.iloc[i])]
    if not idx: return {"events":0,"baseline_events":len(base_idx),"net_avg_pct":None,"median_net_pct":None,"hit_rate_pct":None,"false_rate_pct":None,"avg_mfe_pct":None,"avg_mae_pct":None,"baseline_net_pct":None,"excess_pp":None}
    raw=fwd.iloc[idx].to_numpy(); base=fwd.iloc[base_idx].to_numpy(); cost=cost_bps/10000
    return {"events":len(idx),"baseline_events":len(base_idx),"net_avg_pct":round((raw.mean()-cost)*100,3),
            "baseline_net_pct":round((base.mean()-cost)*100,3) if len(base) else None,
            "excess_pp":round((raw.mean()-base.mean())*100,3) if len(base) else None,
            "median_net_pct":round((np.median(raw)-cost)*100,3),
            "hit_rate_pct":round(((raw>cost).mean()*100),1),
            "false_rate_pct":round(((raw<=cost).mean()*100),1),
            "avg_mfe_pct":round(mfe.iloc[idx].mean()*100,3),
            "avg_mae_pct":round(mae.iloc[idx].mean()*100,3)}

def evaluate(frame):
    d=enrich(frame).dropna(subset=["T3","T3_ACCEL","ATR","DIST_ATR"]).copy()
    if len(d)<220: return {"status":"INSUFFICIENT_HISTORY","bars":len(d)}
    split=int(len(d)*.60)
    # OOS start fixed chronologically; events only counted after this point.
    result={}
    raw=d.EARLY_ACCEL
    result["accel_ha_only"]={str(h):{str(c):summarize(raw,d,h,c) for c in COSTS} for h in HORIZONS}
    for name,b in BANDS.items():
        sig=raw&(d.DIST_ATR>=b["low"])&(d.DIST_ATR<=b["high"])
        result[name]={str(h):{str(c):summarize(sig,d,h,c) for c in COSTS} for h in HORIZONS}
    # Ex-post regime diagnostics use only information available at signal close.
    ema50=ema(d.Close,50)
    up=(d.Close>ema50)&(ema50>ema50.shift(20))
    down=(d.Close<ema50)&(ema50<ema50.shift(20))
    regimes={"bull":up,"bear":down,"sideways":~(up|down)}
    result["regimes"]={}
    for regime,mask in regimes.items():
        result["regimes"][regime]={}
        for variant,sig in (("accel_ha_only",raw),
                            ("early_near_t3",raw&(d.DIST_ATR>=BANDS["early_near_t3"]["low"])&(d.DIST_ATR<=BANDS["early_near_t3"]["high"])),
                            ("near_t3",raw&(d.DIST_ATR>=BANDS["near_t3"]["low"])&(d.DIST_ATR<=BANDS["near_t3"]["high"]))):
            result["regimes"][regime][variant]={str(h):{str(c):summarize(sig,d,h,c,allowed=mask) for c in COSTS} for h in HORIZONS}
    # Fixed six-month OOS blocks: stability check, not parameter optimization.
    result["walk_forward"]={}
    wf_start=d.index[split]
    period_start=pd.Timestamp(year=wf_start.year,month=((wf_start.month-1)//6)*6+1,day=1)
    early_sig=raw&(d.DIST_ATR>=BANDS["early_near_t3"]["low"])&(d.DIST_ATR<=BANDS["early_near_t3"]["high"])
    while period_start<=d.index[-1]:
        period_end=period_start+pd.DateOffset(months=6)
        mask=(d.index>=max(period_start,wf_start))&(d.index<period_end)
        if mask.any():
            label=period_start.strftime("%Y-%m")
            result["walk_forward"][label]={}
            for variant,sig in (("accel_ha_only",raw),("early_near_t3",early_sig)):
                result["walk_forward"][label][variant]={str(h):summarize(sig,d,h,30,allowed=mask) for h in (5,10)}
        period_start=period_end
    return {"status":"OK","bars":len(d),"oos_start":str(d.index[split]),
            "last_bar":str(d.index[-1]),"last_signal":bool(raw.iloc[-1]),
            "last_distance_atr":round(float(d.DIST_ATR.iloc[-1]),3),
            "last_t3_slope":round(float(d.T3_SLOPE.iloc[-1]),5),"variants":result}

def download(symbol,interval,period):
    x=yf.download(symbol,period=period,interval=interval,auto_adjust=True,progress=False,threads=False)
    if x is None or x.empty:return pd.DataFrame()
    if isinstance(x.columns,pd.MultiIndex):x.columns=x.columns.get_level_values(0)
    x=x.loc[:,~x.columns.duplicated()]
    cols=["Open","High","Low","Close"]
    if not set(cols).issubset(x.columns):return pd.DataFrame()
    x=x[cols].apply(pd.to_numeric,errors="coerce").dropna()
    if x.index.tz is not None:x.index=x.index.tz_convert("Europe/Rome").tz_localize(None)
    x=x[~x.index.duplicated(keep="last")].sort_index()
    today=pd.Timestamp.now(tz="Europe/Rome").date()
    return x[[pd.Timestamp(t).date()<today for t in x.index]]

def main():
    warnings.filterwarnings("ignore");OUT.mkdir(exist_ok=True)
    report={"status":"RESEARCH_ONLY","generated_utc":pd.Timestamp.now(tz="UTC").isoformat(),
      "method":"Fixed T3(8,0.7), Wilder ATR(14); early signal requires positive turn in T3 acceleration while slope<=0, green HA and rising HA close. Distance bands fixed in ATR units. Chronological 60/40 split; OOS signal at close, entry next open; non-overlapping events; 30/50 bps round-trip costs. Regime diagnostics use close vs EMA50 and 20-session EMA50 slope; walk-forward diagnostics use fixed six-month OOS blocks without parameter refitting. MFE/MAE are forward intrahorizon excursions, not stop-based returns.",
      "bands":BANDS,"universe":{}}
    for sym,label in UNIVERSE.items():
        try:
            d=download(sym,"1d","5y")
            report["universe"][sym]={"label":label,"daily":evaluate(d) if not d.empty else {"status":"NO_DATA"}}
        except Exception as e:report["universe"][sym]={"label":label,"error":str(e)[:200]}
    (OUT/"ha_t3_early_reversal.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps({"generated_utc":report["generated_utc"],"universe":report["universe"]},indent=2,ensure_ascii=False))
if __name__=="__main__":main()
