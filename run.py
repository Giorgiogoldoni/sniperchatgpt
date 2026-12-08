#!/usr/bin/env python3
"""Batched daily data refresh and independent PAPER engine."""
import json, warnings
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import pandas as pd
import yfinance as yf
from paper_engine import load_state, save_state, process_frame, write_outputs

ROOT=Path(__file__).resolve().parent
warnings.filterwarnings("ignore")

def split_symbol_frame(raw, symbol):
    if raw is None or raw.empty:
        return None
    if getattr(raw.columns,"nlevels",1)>1:
        if symbol in raw.columns.get_level_values(0):
            frame=raw[symbol].copy()
        elif symbol in raw.columns.get_level_values(1):
            frame=raw.xs(symbol,axis=1,level=1).copy()
        else:
            return None
    else:
        frame=raw.copy()
    if not {"Open","High","Low","Close"}.issubset(frame.columns):
        return None
    return frame

def completed_daily_frame(frame, now=None):
    """Exclude today's still-forming candle before the European close."""
    now = now or datetime.now(ZoneInfo("Europe/Rome"))
    if now.hour < 18:
        today = now.date()
        frame = frame[[pd.Timestamp(x).date() < today for x in frame.index]]
    return frame

def main():
    config=json.loads((ROOT/"config.json").read_text(encoding="utf-8"))
    universe=json.loads((ROOT/"data/instrument_universe.json").read_text(encoding="utf-8"))
    state=load_state()
    selected=[x for x in universe["instruments"] if x.get("classification") in {
        "LEVA_LONG","LEVA_SHORT","MATERIE_PRIME_1X","MATERIE_PRIME_LEVA","MATERIE_PRIME_SHORT"
    }]
    batch_size=20
    results=[]
    from three_x_scanner import score_instrument, build_report
    three_x_records=[]
    print(f"SNIPERCHATGPT PAPER ONLY | selected={len(selected)} | batches={(len(selected)+batch_size-1)//batch_size}")
    for start in range(0,len(selected),batch_size):
        batch=selected[start:start+batch_size]
        symbols=[x.get("yahoo") or x.get("id") for x in batch]
        try:
            raw=yf.download(tickers=symbols,period=config["history_period"],interval="1d",
                            auto_adjust=False,actions=True,progress=False,threads=False,
                            group_by="ticker",timeout=25)
        except Exception as exc:
            for inst,symbol in zip(batch,symbols):
                results.append({"symbol":symbol,"category":inst.get("classification"),"status":"ERROR","reason":str(exc)[:200]})
            continue
        for inst,symbol in zip(batch,symbols):
            try:
                frame=split_symbol_frame(raw,symbol)
                if frame is None or frame.empty:
                    results.append({"symbol":symbol,"category":inst.get("classification"),"status":"SKIPPED","reason":"dati assenti o mapping Yahoo non disponibile"})
                    continue
                frame=frame[~frame.index.duplicated(keep="last")].dropna(subset=["Open","High","Low","Close"])
                frame=completed_daily_frame(frame)
                if frame.empty:
                    results.append({"symbol":symbol,"category":inst.get("classification"),"status":"SKIPPED","reason":"nessuna candela giornaliera completata disponibile"})
                    continue
                result=process_frame(state,symbol,inst,frame,config)
                result["category"]=inst.get("classification")
                results.append(result)
                if int(inst.get("leverage") or 0)==3:
                    mark=score_instrument(frame,inst)
                    if mark: three_x_records.append(mark)
            except Exception as exc:
                results.append({"symbol":symbol,"category":inst.get("classification"),"status":"ERROR","reason":str(exc)[:240]})
    save_state(state)
    summary=write_outputs(state)
    status_counts=dict(Counter(x["status"] for x in results))
    category_report={}
    for category in sorted({x.get("classification","UNKNOWN") for x in selected}):
        group=[x for x in results if x.get("category")==category]
        category_report[category]={
            "universe":sum(1 for x in selected if x.get("classification")==category),
            "ok":sum(x["status"]=="OK" for x in group),
            "skipped":sum(x["status"]=="SKIPPED" for x in group),
            "errors":sum(x["status"]=="ERROR" for x in group),
            "signals_cumulative":sum(1 for x in state["signals"] if x.get("category")==category),
            "pending_entries":sum(1 for symbol in state["pending_entries"] if next((z.get("classification") for z in selected if (z.get("yahoo") or z.get("id"))==symbol),None)==category),
            "open_positions":sum(1 for symbol in state["positions"] if next((z.get("classification") for z in selected if (z.get("yahoo") or z.get("id"))==symbol),None)==category)
        }
    # Conservative freshness check: compare the newest downloaded completed
    # candle with the previous weekday (or today after the European close).
    now_rome=datetime.now(ZoneInfo("Europe/Rome"))
    expected=now_rome.date()
    if now_rome.hour<18:
        from datetime import timedelta
        expected-=timedelta(days=1)
    while expected.weekday()>=5:
        expected-=timedelta(days=1)
    observed=max((x.get("latest_date") for x in results if x.get("status")=="OK" and x.get("latest_date")),default=None)
    freshness="OK" if observed and observed>=str(expected) else "STALE_OR_HOLIDAY"
    report={
        "paper_only":True,"run_at_utc":summary["updated_at_utc"],
        "expected_last_market_date":str(expected),
        "observed_last_market_date":observed,
        "market_data_freshness":freshness,
        "universe_total":len(selected),"status_counts":status_counts,
        "by_category":category_report,
        "signals_pending":list(state["pending_entries"].keys()),
        "last_completed_market_date":max(state["last_processed"].values()) if state["last_processed"] else None,
        "open_positions":list(state["positions"].keys()),
        "skipped_or_errors":[x for x in results if x["status"]!="OK"]
    }
    (ROOT/"data"/"last_scan_report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    three_x=build_report(three_x_records,summary["updated_at_utc"],str(expected),observed)
    (ROOT/"data"/"three_x_signals.json").write_text(json.dumps(three_x,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps({"scan_report":report,"three_x_report":three_x,"paper_summary":summary},ensure_ascii=False,indent=2))

if __name__=="__main__": main()
