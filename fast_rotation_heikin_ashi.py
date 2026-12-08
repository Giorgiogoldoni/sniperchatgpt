#!/usr/bin/env python3
"""Compare Heikin-Ashi reversal signals on daily and 5-hour bars. Research only."""
from __future__ import annotations
import json, warnings
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "reports"
UNIVERSE = {"QQQ3.MI":"QQQ3", "3EML.MI":"3EML", "3EUL.MI":"3EUL", "3USL.MI":"3USL"}
COST_BPS = 30
T3_LENGTH = 8
T3_VFACTOR = 0.7

def download(symbol: str, interval: str, period: str = "730d") -> pd.DataFrame:
    raw = yf.download(symbol, period=period, interval=interval, auto_adjust=True,
                      progress=False, threads=False)
    if raw is None or raw.empty:
        return pd.DataFrame()
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    raw = raw.loc[:, ~raw.columns.duplicated()].copy()
    cols = ["Open","High","Low","Close"]
    if not set(cols).issubset(raw.columns):
        return pd.DataFrame()
    raw = raw[cols].apply(pd.to_numeric, errors="coerce").dropna()
    if raw.index.tz is not None:
        raw.index = raw.index.tz_convert("Europe/Rome").tz_localize(None)
    raw = raw[~raw.index.duplicated(keep="last")].sort_index()
    # Use completed sessions only: avoid partially formed daily/hourly bars.
    today = pd.Timestamp.now(tz="Europe/Rome").date()
    raw = raw[[pd.Timestamp(x).date() < today for x in raw.index]]
    return raw

def five_hour_bars(hourly: pd.DataFrame) -> pd.DataFrame:
    """Group consecutive hourly observations into 5-hour blocks within each session."""
    if hourly.empty:
        return hourly.copy()
    d = hourly.copy()
    session = pd.Series(d.index.date, index=d.index)
    slot = d.groupby(session, sort=False).cumcount() // 5
    keys = pd.DataFrame({"session": session, "slot": slot}, index=d.index)
    grouped = d.groupby([keys["session"], keys["slot"]], sort=False)
    out = grouped.agg({"Open":"first","High":"max","Low":"min","Close":"last"})
    last_times = grouped.apply(lambda x: x.index[-1])
    out.index = pd.DatetimeIndex(last_times.to_numpy())
    return out.sort_index()

def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()

def heikin_ashi_t3(frame: pd.DataFrame) -> pd.DataFrame:
    d = frame.copy()
    ha_close = (d.Open + d.High + d.Low + d.Close) / 4
    ha_open = pd.Series(index=d.index, dtype=float)
    if len(d):
        ha_open.iloc[0] = (d.Open.iloc[0] + d.Close.iloc[0]) / 2
        for i in range(1, len(d)):
            ha_open.iloc[i] = (ha_open.iloc[i-1] + ha_close.iloc[i-1]) / 2
    d["HA_OPEN"], d["HA_CLOSE"] = ha_open, ha_close
    d["HA_GREEN"] = d.HA_CLOSE > d.HA_OPEN
    e1=ema(ha_close,T3_LENGTH); e2=ema(e1,T3_LENGTH); e3=ema(e2,T3_LENGTH)
    e4=ema(e3,T3_LENGTH); e5=ema(e4,T3_LENGTH); e6=ema(e5,T3_LENGTH)
    v=T3_VFACTOR
    c1=-(v**3); c2=3*v**2+3*v**3; c3=-6*v**2-3*v-3*v**3; c4=1+3*v+3*v**2+v**3
    d["T3"] = c1*e6+c2*e5+c3*e4+c4*e3
    d["HA_COLOR_FLIP"] = d.HA_GREEN & ~d.HA_GREEN.shift(1).fillna(False)
    d["HA_T3_CROSS"] = (d.HA_CLOSE > d.T3) & (d.HA_CLOSE.shift(1) <= d.T3.shift(1)) & d.HA_GREEN
    return d

def metric(signal: pd.Series, frame: pd.DataFrame, horizon: int, split: int) -> dict:
    fwd = frame.Close.shift(-horizon) / frame.Open.shift(-1) - 1
    sig = signal.fillna(False).to_numpy(dtype=bool)
    vals = fwd.to_numpy()
    start = split
    positions=[]
    next_allowed=start
    for i in range(start, len(frame)-horizon-1):
        if sig[i] and np.isfinite(vals[i]) and i >= next_allowed:
            positions.append(i); next_allowed=i+horizon
    base_pos=[i for i in range(start,len(frame)-horizon-1,horizon) if np.isfinite(vals[i])]
    ev=vals[positions]; base=vals[base_pos]
    if len(ev)==0 or len(base)==0:
        return {"events":len(ev),"net_avg_pct":None,"hit_rate_pct":None,"false_rate_pct":None,"excess_pp":None}
    cost=COST_BPS/10000
    delayed_fwd = frame.Close.shift(-(horizon+1)) / frame.Open.shift(-2) - 1
    delayed_avg = float(delayed_fwd.iloc[positions].mean()) if len(positions) and len(frame)>horizon+2 else None
    return {"events":len(ev),
            "net_avg_pct":round(float((ev.mean()-cost)*100),3),
            "median_net_pct":round(float((np.median(ev)-cost)*100),3),
            "hit_rate_pct":round(float(((ev-cost)>0).mean()*100),2),
            "false_rate_pct":round(float(((ev-cost)<=0).mean()*100),2),
            "baseline_net_pct":round(float((base.mean()-cost)*100),3),
            "excess_pp":round(float((ev.mean()-base.mean())*100),3),
            "delay_net_avg_pct":round((delayed_avg-cost)*100,3) if delayed_avg is not None else None}

def evaluate(frame: pd.DataFrame) -> dict:
    d=heikin_ashi_t3(frame).dropna(subset=["T3"]).copy()
    if len(d)<120:
        return {"status":"INSUFFICIENT_HISTORY","bars":len(d)}
    split=int(len(d)*0.60)
    results={}
    for name in ("HA_COLOR_FLIP","HA_T3_CROSS"):
        results[name]={str(h):metric(d[name],d,h,split) for h in (1,2,3,5)}
    return {"status":"OK","bars":len(d),"first_bar":str(d.index[0]),"last_bar":str(d.index[-1]),
            "oos_start":str(d.index[split]),"results":results,
            "latest":{"ha_green":bool(d.HA_GREEN.iloc[-1]),"ha_close":round(float(d.HA_CLOSE.iloc[-1]),4),
                      "t3":round(float(d.T3.iloc[-1]),4),"ha_t3_cross":bool(d.HA_T3_CROSS.iloc[-1]),
                      "ha_color_flip":bool(d.HA_COLOR_FLIP.iloc[-1])}}

def main():
    warnings.filterwarnings("ignore")
    OUT.mkdir(exist_ok=True)
    report={"generated_utc":pd.Timestamp.now(tz="UTC").isoformat(),
            "status":"RESEARCH_ONLY_NOT_A_TRADING_STRATEGY","cost_bps_round_trip":COST_BPS,
            "method":"Daily and 5-hour bars on common intraday-available period; 5-hour bars aggregate consecutive hourly observations within each session in groups of five. HA color flip and HA-close/T3 bullish cross; signal at bar close, entry next bar open; chronological 60/40 split; non-overlapping OOS events.",
            "universe":{}}
    for symbol,name in UNIVERSE.items():
        try:
            daily=download(symbol,"1d","730d")
            hourly=download(symbol,"1h","730d")
            five=five_hour_bars(hourly)
            common_start = None
            common_end = None
            daily_test, five_test = daily.copy(), five.copy()
            if len(daily_test) and len(five_test):
                common_start = max(daily_test.index.min().normalize(), five_test.index.min().normalize())
                common_end = min(daily_test.index.max().normalize(), five_test.index.max().normalize())
                daily_test = daily_test[(daily_test.index >= common_start) & (daily_test.index.normalize() <= common_end)]
                five_test = five_test[(five_test.index.normalize() >= common_start) & (five_test.index.normalize() <= common_end)]
            age_days = int((pd.Timestamp.now(tz="Europe/Rome").tz_localize(None).normalize() - five.index[-1].normalize()).days) if len(five) else None
            report["universe"][symbol]={"name":name,
                "daily":evaluate(daily_test) if len(daily_test) else {"status":"NO_DATA"},
                "five_hour":evaluate(five_test) if len(five_test) else {"status":"NO_INTRADAY_DATA"},
                "common_period":{"start":str(common_start.date()) if common_start is not None else None,
                                 "end":str(common_end.date()) if common_end is not None else None},
                "intraday_last_bar":str(five.index[-1]) if len(five) else None,
                "intraday_age_days":age_days,
                "intraday_fresh":bool(age_days is not None and age_days <= 30),
                "daily_current_last_bar":str(daily.index[-1]) if len(daily) else None,
                "hourly_bars":len(hourly),"five_hour_bars":len(five)}
        except Exception as exc:
            report["universe"][symbol]={"name":name,"status":"ERROR","reason":str(exc)[:240]}
    (OUT/"fast_rotation_heikin_ashi.json").write_text(json.dumps(report,indent=2,ensure_ascii=False,default=str)+"\n",encoding="utf-8")
    print(json.dumps({"generated_utc":report["generated_utc"],"universe":report["universe"]},indent=2,ensure_ascii=False))

if __name__=="__main__":
    main()
