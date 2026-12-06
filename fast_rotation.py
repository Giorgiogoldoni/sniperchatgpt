#!/usr/bin/env python3
"""Fast-momentum research for QQQ3, 3EML, 3EUL, 3USL; XEON is the cash benchmark.
Research only: signals execute on the next bar open; no broker integration.
"""
from __future__ import annotations
import json, math, warnings
from pathlib import Path
import pandas as pd
import yfinance as yf

ROOT=Path(__file__).resolve().parent
OUT=ROOT/"reports"
UNIVERSE={
    "QQQ3.MI":{"ticker":"QQQ3","name":"WisdomTree Nasdaq 100 3x","role":"LEVERAGED"},
    "3EML.MI":{"ticker":"3EML","name":"WisdomTree Emerging Markets 3x","role":"LEVERAGED"},
    "3EUL.MI":{"ticker":"3EUL","name":"WisdomTree EURO STOXX 50 3x","role":"LEVERAGED"},
    "3USL.MI":{"ticker":"3USL","name":"WisdomTree S&P 500 3x","role":"LEVERAGED"},
    "XEON.MI":{"ticker":"XEON","name":"Xtrackers EUR Overnight Rate Swap","role":"CASH"},
}
COST_BPS=30
ATR_STOP=2.0
MAX_HOLD=20
MIN_BARS=100

def _rsi(close: pd.Series, period: int=6) -> pd.Series:
    d=close.diff()
    up=d.clip(lower=0).ewm(alpha=1/period,adjust=False,min_periods=period).mean()
    dn=(-d.clip(upper=0)).ewm(alpha=1/period,adjust=False,min_periods=period).mean()
    rs=up/dn.replace(0,float("nan"))
    return (100-100/(1+rs)).fillna(50)

def add_fast_indicators(frame: pd.DataFrame) -> pd.DataFrame:
    required={"Open","High","Low","Close"}
    if not required.issubset(frame.columns):
        raise ValueError(f"OHLC mancanti: {sorted(required-set(frame.columns))}")
    d=frame.copy().sort_index()
    for c in required: d[c]=pd.to_numeric(d[c],errors="coerce")
    d=d.dropna(subset=list(required))
    delta=d.Close.diff()
    gains=delta.clip(lower=0).rolling(5,min_periods=5).sum()
    losses=(-delta.clip(upper=0)).rolling(5,min_periods=5).sum()
    d["CMO5"]=100*(gains-losses)/(gains+losses).replace(0,float("nan"))
    fast=d.Close.ewm(span=3,adjust=False).mean()
    slow=d.Close.ewm(span=10,adjust=False).mean()
    d["MACD_FAST"]=fast-slow
    d["MACD_SIGNAL"]=d.MACD_FAST.ewm(span=16,adjust=False).mean()
    d["MACD_HIST"]=d.MACD_FAST-d.MACD_SIGNAL
    hh=d.High.rolling(5,min_periods=5).max()
    ll=d.Low.rolling(5,min_periods=5).min()
    d["WILLR5"]=-100*(hh-d.Close)/(hh-ll).replace(0,float("nan"))
    # Fast QQE: RSI(6), EMA(3), Wilder-smoothed RSI movement(5), factor 2.5.
    d["QQE_RSI"]= _rsi(d.Close,6).ewm(span=3,adjust=False).mean()
    rsi_delta=d.QQE_RSI.diff().abs()
    d["QQE_ATR"]=rsi_delta.ewm(alpha=1/5,adjust=False,min_periods=5).mean()
    d["QQE_LONG_BAND"]=d.QQE_RSI-2.5*d.QQE_ATR
    d["QQE_SHORT_BAND"]=d.QQE_RSI+2.5*d.QQE_ATR
    trend=[]; long_band=[]; short_band=[]; state=0
    for i in range(len(d)):
        r=d.QQE_RSI.iloc[i]; lb=d.QQE_LONG_BAND.iloc[i]; sb=d.QQE_SHORT_BAND.iloc[i]
        if not (math.isfinite(r) and math.isfinite(lb) and math.isfinite(sb)):
            trend.append(0); long_band.append(float("nan")); short_band.append(float("nan")); continue
        if i and state>=0 and r< (short_band[-1] if math.isfinite(short_band[-1]) else sb): state=-1
        elif i and state<=0 and r> (long_band[-1] if math.isfinite(long_band[-1]) else lb): state=1
        elif state==0: state=1 if r>=50 else -1
        prev_l=long_band[-1] if i and math.isfinite(long_band[-1]) else lb
        prev_s=short_band[-1] if i and math.isfinite(short_band[-1]) else sb
        long_band.append(max(lb,prev_l) if state>=0 else lb)
        short_band.append(min(sb,prev_s) if state<=0 else sb)
        trend.append(state)
    d["QQE_TREND"]=trend
    prev_close=d.Close.shift(1)
    tr=pd.concat([d.High-d.Low,(d.High-prev_close).abs(),(d.Low-prev_close).abs()],axis=1).max(axis=1)
    d["ATR14"]=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    d["CMO_UP"]=(d.CMO5>d.CMO5.shift(1))
    d["MACD_UP"]=(d.MACD_HIST>d.MACD_HIST.shift(1))
    d["WILLR_UP"]=(d.WILLR5>d.WILLR5.shift(1))
    d["CMO_LONG"]=(d.CMO5>0)&d.CMO_UP
    d["MACD_LONG"]=(d.MACD_HIST>0)&d.MACD_UP
    d["WILLR_LONG"]=(d.WILLR5>-50)&d.WILLR_UP
    d["QQE_LONG"]=(d.QQE_TREND>0)&(d.QQE_RSI>50)
    d["FAST_SCORE"]=d[["CMO_LONG","MACD_LONG","WILLR_LONG","QQE_LONG"]].astype(int).sum(axis=1)
    d["COMBO_ENTRY"]=(d.FAST_SCORE>=3)&(d.CMO_UP|d.MACD_UP)&(d.ATR14>0)
    return d

def _simulate(df: pd.DataFrame, mode: str, cost_bps: int=COST_BPS) -> dict:
    if df.empty: return {"trades":0,"total_return_pct":0.0,"max_drawdown_pct":0.0}
    entries={
        "CMO":df.CMO_LONG.fillna(False),
        "MACD":df.MACD_LONG.fillna(False),
        "QQE":df.QQE_LONG.fillna(False),
        "COMBO":df.COMBO_ENTRY.fillna(False),
    }
    entry=entries[mode]
    equity=1.0; peak=1.0; maxdd=0.0; position=None; pending=None
    curve=[]; trades=[]; prev_close=None
    for i,(dt,row) in enumerate(df.iterrows()):
        op,hi,lo,cl=[float(row[x]) for x in ("Open","High","Low","Close")]
        if not all(math.isfinite(x) and x>0 for x in (op,hi,lo,cl)): continue
        if position is not None:
            # Mark overnight/gap return from prior close to today's open.
            if prev_close and prev_close>0: equity*=op/prev_close
            exit_price=None; reason=None
            if lo<=position["stop"]:
                exit_price=op if op<position["stop"] else position["stop"]; reason="ATR_STOP"
            elif pending=="EXIT":
                exit_price=op; reason="MOMENTUM_EXIT"
            else:
                position["bars"]+=1
                if position["bars"]>=MAX_HOLD:
                    exit_price=cl; reason="MAX_HOLD"
            if exit_price is not None:
                # Equity is marked to today's open above; add only open-to-exit
                # movement and deduct the round-trip cost once.
                equity*=exit_price/op
                equity*=1-cost_bps/10000
                gross=exit_price/position["entry"]-1
                net=gross-cost_bps/10000
                trades.append({"entry_date":position["date"],"exit_date":str(dt),"gross_pct":round(gross*100,4),"net_pct":round(net*100,4),"reason":reason})
                position=None; pending=None
            else:
                equity*=cl/op
                pending="EXIT" if not bool(entry.iloc[i]) else None
        elif pending=="ENTRY":
            atr=float(df.ATR14.iloc[i-1]) if i>0 else float("nan")
            if math.isfinite(atr) and atr>0:
                position={"date":str(df.index[i-1]),"entry":op,"stop":op-ATR_STOP*atr,"bars":0}
                equity*=cl/op
            pending=None
        if position is None and pending is None and i<len(df)-1 and bool(entry.iloc[i]):
            pending="ENTRY"
        peak=max(peak,equity); maxdd=min(maxdd,(equity/peak-1)*100)
        curve.append(equity)
        prev_close=cl
    if position is not None:
        gross=float(df.Close.iloc[-1])/position["entry"]-1
        net=gross-cost_bps/10000; equity*=1+net
        trades.append({"entry_date":position["date"],"exit_date":str(df.index[-1]),"gross_pct":round(gross*100,4),"net_pct":round(net*100,4),"reason":"END_OF_DATA"})
    n=len(trades); vals=[x["net_pct"] for x in trades]
    wins=[x for x in vals if x>0]; losses=[x for x in vals if x<0]
    years=max((df.index[-1]-df.index[0]).total_seconds()/(365.25*24*3600),1/365.25)
    total=(equity-1)*100
    cagr=((equity**(1/years))-1)*100 if equity>0 else -100
    gross_profit=sum(wins); gross_loss=abs(sum(losses))
    return {"trades":n,"win_rate_pct":round(len(wins)/n*100,2) if n else 0,
        "avg_trade_net_pct":round(sum(vals)/n,3) if n else 0,
        "profit_factor":round(gross_profit/gross_loss,3) if gross_loss else (999 if gross_profit else 0),
        "total_return_pct":round(total,2),"cagr_approx_pct":round(cagr,2),
        "max_drawdown_pct":round(maxdd,2),"cost_bps_round_trip":cost_bps,"trades_detail":trades}

def _download(symbol: str, interval: str):
    if interval=="1d":
        raw=yf.download(symbol,period="max",interval="1d",auto_adjust=True,progress=False,threads=False)
        if raw is not None and not raw.empty:
            # At the scheduled morning run, today's daily candle is still forming.
            raw=raw[[pd.Timestamp(x).date() < pd.Timestamp.now(tz="Europe/Rome").date() for x in raw.index]]
        return raw
    raw=yf.download(symbol,period="730d",interval="60m",auto_adjust=True,progress=False,threads=False)
    if raw is None or raw.empty: return raw
    if isinstance(raw.columns,pd.MultiIndex): raw.columns=raw.columns.get_level_values(0)
    # Convert to Rome local time and aggregate hourly data into 4-hour bars.
    if raw.index.tz is None: raw.index=raw.index.tz_localize("UTC")
    raw.index=raw.index.tz_convert("Europe/Rome")
    bars=raw.resample("4h",origin="start_day",offset="1h",label="right",closed="right").agg(
        {"Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"}).dropna(subset=["Open","High","Low","Close"])
    # Do not evaluate a still-forming 4-hour candle.
    now=pd.Timestamp.now(tz="Europe/Rome")
    bars=bars[bars.index<=now]
    return bars

def main():
    warnings.filterwarnings("ignore")
    OUT.mkdir(exist_ok=True)
    results={"generated_utc":pd.Timestamp.now(tz="UTC").isoformat(),"paper_only":True,
      "universe":UNIVERSE,"method":"CMO5, MACD(3,10,16), Williams %R(5), fast QQE RSI(6)/EMA(3); combo requires 3/4; ATR14 x 2 stop; next-bar execution; 30 bps round-trip cost",
      "timeframes":{},"data_audit":[]}
    all_signals=[]
    for tf in ("1d","4h"):
        tf_results={}
        for symbol,meta in UNIVERSE.items():
            try:
                frame=_download(symbol,tf)
                if frame is None or frame.empty or not {"Open","High","Low","Close"}.issubset(frame.columns):
                    results["data_audit"].append({"timeframe":tf,"symbol":symbol,"status":"NO_DATA"}); continue
                frame=frame.dropna(subset=["Open","High","Low","Close"])
                if len(frame)<MIN_BARS:
                    results["data_audit"].append({"timeframe":tf,"symbol":symbol,"status":"INSUFFICIENT","bars":len(frame)}); continue
                if meta["role"]=="CASH":
                    close=frame.Close.dropna()
                    ret=(close.iloc[-1]/close.iloc[0]-1)*100 if len(close)>1 else 0
                    tf_results[symbol]={"role":"CASH_BENCHMARK","bars":len(frame),"first_date":str(frame.index[0]),"last_date":str(frame.index[-1]),"buy_hold_return_pct":round(ret,2)}
                    results["data_audit"].append({"timeframe":tf,"symbol":symbol,"status":"OK","bars":len(frame)})
                    continue
                d=add_fast_indicators(frame)
                stats={m:_simulate(d,m) for m in ("CMO","MACD","QQE","COMBO")}
                last=d.iloc[-1]
                tf_results[symbol]={"role":"LEVERAGED","bars":len(d),"first_date":str(d.index[0]),"last_date":str(d.index[-1]),
                    "last_close":round(float(last.Close),5),"cmo5":round(float(last.CMO5),2) if pd.notna(last.CMO5) else None,
                    "macd_hist":round(float(last.MACD_HIST),6) if pd.notna(last.MACD_HIST) else None,
                    "willr5":round(float(last.WILLR5),2) if pd.notna(last.WILLR5) else None,
                    "qqe_trend":int(last.QQE_TREND),"fast_score":int(last.FAST_SCORE),
                    "current_combo_signal":bool(last.COMBO_ENTRY),"variants":stats}
                all_signals.append({"timeframe":tf,"symbol":symbol,"date":str(d.index[-1]),"score":int(last.FAST_SCORE),
                    "cmo5":tf_results[symbol]["cmo5"],"macd_hist":tf_results[symbol]["macd_hist"],
                    "willr5":tf_results[symbol]["willr5"],"qqe_trend":int(last.QQE_TREND),
                    "signal":"BUY_SETUP" if bool(last.COMBO_ENTRY) else ("WATCH" if int(last.FAST_SCORE)==2 else "CASH/WAIT")})
                results["data_audit"].append({"timeframe":tf,"symbol":symbol,"status":"OK","bars":len(d)})
            except Exception as exc:
                results["data_audit"].append({"timeframe":tf,"symbol":symbol,"status":"ERROR","reason":str(exc)[:240]})
        results["timeframes"][tf]=tf_results
    results["latest_signals"]=all_signals
    (OUT/"fast_rotation_backtest.json").write_text(json.dumps(results,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    pd.DataFrame(all_signals).to_csv(OUT/"fast_rotation_signals.csv",index=False)
    pd.DataFrame(results["data_audit"]).to_csv(OUT/"fast_rotation_data_audit.csv",index=False)
    print(json.dumps({"data_audit":results["data_audit"],"latest_signals":all_signals},indent=2,ensure_ascii=False))

if __name__=="__main__": main()
