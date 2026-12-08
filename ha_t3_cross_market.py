#!/usr/bin/env python3
"""Cross-market research: Heikin Ashi + Tillson T3. Research only; no orders."""
from __future__ import annotations
import json, warnings
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf

ROOT=Path(__file__).resolve().parent
OUT=ROOT/"reports"
UNIVERSE={
    "QQQ":"Nasdaq 100 ETF","XLK":"US technology ETF","SMH":"Semiconductors ETF",
    "GLD":"Gold ETF","^GDAXI":"DAX index","FEZ":"Euro Stoxx 50 ETF",
    "NVDA":"Nvidia","MSFT":"Microsoft","AMZN":"Amazon","AVGO":"Broadcom",
}
COST_BPS=30
T3_LENGTH=8
T3_VFACTOR=0.7
DAILY_HORIZONS=(1,3,5,10)
FOUR_HOUR_HORIZONS=(1,2,4,8)

def download(symbol:str, interval:str, period:str)->pd.DataFrame:
    raw=yf.download(symbol,period=period,interval=interval,auto_adjust=True,
                    progress=False,threads=False)
    if raw is None or raw.empty: return pd.DataFrame()
    if isinstance(raw.columns,pd.MultiIndex): raw.columns=raw.columns.get_level_values(0)
    raw=raw.loc[:,~raw.columns.duplicated()].copy()
    cols=["Open","High","Low","Close"]
    if not set(cols).issubset(raw.columns): return pd.DataFrame()
    raw=raw[cols].apply(pd.to_numeric,errors="coerce").dropna()
    if raw.index.tz is not None: raw.index=raw.index.tz_convert("Europe/Rome").tz_localize(None)
    raw=raw[~raw.index.duplicated(keep="last")].sort_index()
    today=pd.Timestamp.now(tz="Europe/Rome").date()
    return raw[[pd.Timestamp(x).date()<today for x in raw.index]]

def aggregate_bars(hourly:pd.DataFrame, width:int=4)->pd.DataFrame:
    if hourly.empty: return hourly.copy()
    d=hourly.copy()
    sessions=pd.Series(d.index.date,index=d.index)
    slot=d.groupby(sessions,sort=False).cumcount()//width
    keys=pd.DataFrame({"session":sessions,"slot":slot},index=d.index)
    grouped=d.groupby([keys.session,keys.slot],sort=False)
    out=grouped.agg({"Open":"first","High":"max","Low":"min","Close":"last"})
    out.index=pd.DatetimeIndex(grouped.apply(lambda x:x.index[-1]).to_numpy())
    return out.sort_index()

def ema(s:pd.Series,n:int)->pd.Series:
    return s.ewm(span=n,adjust=False,min_periods=n).mean()

def add_signals(frame:pd.DataFrame)->pd.DataFrame:
    d=frame.copy()
    hc=(d.Open+d.High+d.Low+d.Close)/4
    ho=pd.Series(index=d.index,dtype=float)
    if len(d):
        ho.iloc[0]=(d.Open.iloc[0]+d.Close.iloc[0])/2
        for i in range(1,len(d)): ho.iloc[i]=(ho.iloc[i-1]+hc.iloc[i-1])/2
    d["HA_OPEN"],d["HA_CLOSE"]=ho,hc
    d["HA_GREEN"]=hc>ho
    e1=ema(hc,T3_LENGTH); e2=ema(e1,T3_LENGTH); e3=ema(e2,T3_LENGTH)
    e4=ema(e3,T3_LENGTH); e5=ema(e4,T3_LENGTH); e6=ema(e5,T3_LENGTH)
    v=T3_VFACTOR
    c1=-(v**3); c2=3*v**2+3*v**3; c3=-6*v**2-3*v-3*v**3; c4=1+3*v+3*v**2+v**3
    d["T3"]=c1*e6+c2*e5+c3*e4+c4*e3
    slope=d.T3.diff()
    accel=slope.diff()
    d["T3_SLOPE"]=slope
    d["T3_ACCEL"]=accel
    d["HA_T3_CROSS"]=(hc>d.T3)&(hc.shift(1)<=d.T3.shift(1))&d.HA_GREEN
    # First positive T3 slope after a flat/falling T3; avoids counting every trend bar.
    d["HA_T3_SLOPE_TURN"]=(slope>0)&(slope.shift(1)<=0)&d.HA_GREEN
    # Acceleration turns positive while T3 is still flat/falling: deliberately earlier, noisier.
    d["HA_T3_ACCEL_TURN"]=(accel>0)&(accel.shift(1)<=0)&(slope<=0)&d.HA_GREEN&(hc>hc.shift(1))
    return d

def event_metrics(signal:pd.Series,frame:pd.DataFrame,horizon:int,split:int)->dict:
    fwd=frame.Close.shift(-horizon)/frame.Open.shift(-1)-1
    delayed=frame.Close.shift(-(horizon+1))/frame.Open.shift(-2)-1
    sig=signal.fillna(False).to_numpy(dtype=bool)
    vals=fwd.to_numpy()
    pos=[]; next_allowed=split
    for i in range(split,len(frame)-horizon-1):
        if sig[i] and np.isfinite(vals[i]) and i>=next_allowed:
            pos.append(i); next_allowed=i+horizon
    base=[i for i in range(split,len(frame)-horizon-1,horizon) if np.isfinite(vals[i])]
    if not pos or not base:
        return {"events":len(pos),"baseline_events":len(base),"net_avg_pct":None,"excess_pp":None}
    ev=vals[pos]; bv=vals[base]; cost=COST_BPS/10000
    delay=delayed.to_numpy()[pos]
    return {
        "events":len(pos),"baseline_events":len(base),
        "net_avg_pct":round(float((ev.mean()-cost)*100),3),
        "median_net_pct":round(float((np.median(ev)-cost)*100),3),
        "hit_rate_pct":round(float(((ev-cost)>0).mean()*100),1),
        "false_rate_pct":round(float(((ev-cost)<=0).mean()*100),1),
        "baseline_net_pct":round(float((bv.mean()-cost)*100),3),
        "excess_pp":round(float((ev.mean()-bv.mean())*100),3),
        "delay_net_avg_pct":round(float((np.nanmean(delay)-cost)*100),3) if np.isfinite(delay).any() else None,
    }

def evaluate(frame:pd.DataFrame,horizons:tuple[int,...])->dict:
    d=add_signals(frame).dropna(subset=["T3","T3_SLOPE","T3_ACCEL"]).copy()
    if len(d)<180: return {"status":"INSUFFICIENT_HISTORY","bars":len(d)}
    split=int(len(d)*0.60)
    names=("HA_T3_CROSS","HA_T3_SLOPE_TURN","HA_T3_ACCEL_TURN")
    return {"status":"OK","bars":len(d),"first_bar":str(d.index[0]),"last_bar":str(d.index[-1]),
            "oos_start":str(d.index[split]),"results":{
                n:{str(h):event_metrics(d[n],d,h,split) for h in horizons} for n in names},
            "latest":{"ha_green":bool(d.HA_GREEN.iloc[-1]),
                "ha_close":round(float(d.HA_CLOSE.iloc[-1]),4),
                "t3":round(float(d.T3.iloc[-1]),4),
                "t3_slope_pct":round(float(d.T3_SLOPE.iloc[-1]/d.T3.iloc[-1]*100),4),
                "cross":bool(d.HA_T3_CROSS.iloc[-1]),
                "slope_turn":bool(d.HA_T3_SLOPE_TURN.iloc[-1]),
                "accel_turn":bool(d.HA_T3_ACCEL_TURN.iloc[-1])}}

def main():
    warnings.filterwarnings("ignore")
    OUT.mkdir(exist_ok=True)
    report={"generated_utc":pd.Timestamp.now(tz="UTC").isoformat(),
      "status":"RESEARCH_ONLY_NOT_A_TRADING_STRATEGY","cost_round_trip_bps":COST_BPS,
      "t3":{"length":T3_LENGTH,"volume_factor":T3_VFACTOR},
      "method":"Fixed HA/T3 parameters; signal confirmed at bar close and entered next bar open; chronological 60/40 split; non-overlapping OOS events; net returns subtract 30 bps round-trip. Excess compares signal events with a regular non-overlapping calendar sample. Daily and 4h results are evaluated separately and are not directly comparable per bar.",
      "universe":{}}
    for symbol,label in UNIVERSE.items():
      item={"label":label}
      try:
        daily=download(symbol,"1d","5y")
        hourly=download(symbol,"1h","730d")
        four=aggregate_bars(hourly,4)
        item["daily"]=evaluate(daily,DAILY_HORIZONS) if not daily.empty else {"status":"NO_DATA"}
        item["four_hour"]=evaluate(four,FOUR_HOUR_HORIZONS) if not four.empty else {"status":"NO_INTRADAY_DATA"}
        item["four_hour_last_bar"]=str(four.index[-1]) if len(four) else None
        age=int((pd.Timestamp.now(tz="Europe/Rome").tz_localize(None).normalize()-four.index[-1].normalize()).days) if len(four) else None
        item["four_hour_age_days"]=age
        item["four_hour_fresh"]=bool(age is not None and age<=10)
        item["hourly_bars"]=len(hourly)
      except Exception as exc:
        item["error"]=str(exc)[:240]
      report["universe"][symbol]=item
    (OUT/"ha_t3_cross_market.json").write_text(json.dumps(report,indent=2,ensure_ascii=False,default=str)+"\n",encoding="utf-8")
    print(json.dumps({"generated_utc":report["generated_utc"],"universe":report["universe"]},indent=2,ensure_ascii=False))
if __name__=="__main__": main()
