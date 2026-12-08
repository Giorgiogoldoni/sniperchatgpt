#!/usr/bin/env python3
"""Event study for anticipatory signals in Fast Rotation. Research only; no orders."""
from __future__ import annotations
import json, warnings
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "reports"
COST_BPS = 30
MIN_BARS = 180
UNIVERSE = {
    "QQQ3.MI": {"name": "QQQ3", "underlying": "QQQ", "proxy": "Nasdaq-100 ETF"},
    "3EML.MI": {"name": "3EML", "underlying": "EEM", "proxy": "MSCI Emerging Markets ETF"},
    "3EUL.MI": {"name": "3EUL", "underlying": "^STOXX50E", "proxy": "EURO STOXX 50 index"},
    "3USL.MI": {"name": "3USL", "underlying": "SPY", "proxy": "S&P 500 ETF"},
}
CASH = "XEON.MI"

def _download_daily(symbol: str) -> pd.DataFrame:
    raw = yf.download(symbol, period="max", interval="1d", auto_adjust=True,
                      progress=False, threads=False)
    if raw is None or raw.empty:
        return pd.DataFrame()
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    raw = raw.loc[:, ~raw.columns.duplicated()].copy()
    required = ["Open", "High", "Low", "Close"]
    if not set(required).issubset(raw.columns):
        return pd.DataFrame()
    if "Volume" not in raw:
        raw["Volume"] = 0.0
    raw = raw[required + ["Volume"]].apply(pd.to_numeric, errors="coerce").dropna(subset=required)
    if raw.index.tz is not None:
        raw.index = raw.index.tz_localize(None)
    # Exclude today's unfinished daily candle in Europe/Rome.
    today = pd.Timestamp.now(tz="Europe/Rome").date()
    raw = raw[[pd.Timestamp(x).date() < today for x in raw.index]]
    return raw[~raw.index.duplicated(keep="last")].sort_index()

def _rsi(close: pd.Series, period: int) -> pd.Series:
    delta = close.diff()
    up = delta.clip(lower=0).ewm(alpha=1/period, adjust=False, min_periods=period).mean()
    down = (-delta.clip(upper=0)).ewm(alpha=1/period, adjust=False, min_periods=period).mean()
    rs = up / down.replace(0, np.nan)
    return (100 - 100/(1+rs)).fillna(50)

def _cmf(frame: pd.DataFrame, period: int = 20) -> pd.Series:
    spread = (frame["High"] - frame["Low"]).replace(0, np.nan)
    mfm = ((frame["Close"] - frame["Low"]) - (frame["High"] - frame["Close"])) / spread
    mfv = mfm.fillna(0) * frame["Volume"].fillna(0)
    vol = frame["Volume"].rolling(period, min_periods=period).sum().replace(0, np.nan)
    return mfv.rolling(period, min_periods=period).sum() / vol

def build_features(frame: pd.DataFrame) -> pd.DataFrame:
    d = frame.copy().sort_index()
    close, high, low = d["Close"], d["High"], d["Low"]
    mid = close.rolling(20, min_periods=20).mean()
    sd = close.rolling(20, min_periods=20).std(ddof=0)
    upper, lower = mid + 2*sd, mid - 2*sd
    d["BB_WIDTH"] = (upper-lower) / mid.replace(0, np.nan)
    d["BB_WIDTH_PCTL"] = d["BB_WIDTH"].rolling(120, min_periods=60).rank(pct=True)
    prev_close = close.shift(1)
    tr = pd.concat([high-low, (high-prev_close).abs(), (low-prev_close).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1/20, adjust=False, min_periods=20).mean()
    kc_mid = close.ewm(span=20, adjust=False).mean()
    d["SQUEEZE"] = (upper < kc_mid + 1.5*atr) & (lower > kc_mid - 1.5*atr)
    prior_squeeze = d["SQUEEZE"].shift(1).rolling(5, min_periods=1).max().fillna(0).astype(bool)
    d["SQUEEZE_RELEASE"] = prior_squeeze & (d["BB_WIDTH"] > d["BB_WIDTH"].shift(1))
    d["RSI2"] = _rsi(close, 2)
    d["RSI2_REBOUND"] = (d["RSI2"].shift(1) < 10) & (d["RSI2"] >= 10)
    hh, ll = high.rolling(5, min_periods=5).max(), low.rolling(5, min_periods=5).min()
    d["WILLR5"] = -100*(hh-close)/(hh-ll).replace(0, np.nan)
    d["WILLR_REBOUND"] = (d["WILLR5"].shift(1) < -90) & (d["WILLR5"] >= -90)
    d["CMF20"] = _cmf(d)
    d["CMF_IMPROVING"] = (d["CMF20"] > 0) & (d["CMF20"] > d["CMF20"].shift(1))
    prior_price_low = low.shift(1).rolling(10, min_periods=10).min()
    prior_rsi_low = d["RSI2"].shift(1).rolling(10, min_periods=10).min()
    d["RSI_BULL_DIV"] = (low <= prior_price_low*1.005) & (d["RSI2"] >= prior_rsi_low+5)
    flags = ["SQUEEZE_RELEASE", "RSI2_REBOUND", "WILLR_REBOUND", "CMF_IMPROVING", "RSI_BULL_DIV"]
    d["PREDICTOR_SCORE"] = d[flags].fillna(False).astype(int).sum(axis=1)
    d["ANTICIPATORY_2OF5"] = d["PREDICTOR_SCORE"] >= 2
    return d

def _underlying_context(proxy: pd.DataFrame) -> pd.DataFrame:
    c = proxy["Close"]
    out = pd.DataFrame(index=proxy.index)
    out["proxy_roc5"] = c.pct_change(5)
    out["proxy_roc20"] = c.pct_change(20)
    out["proxy_positive_5d"] = out["proxy_roc5"] > 0
    out["proxy_positive_20d"] = out["proxy_roc20"] > 0
    return out

def _event_stats(signal: pd.Series, forward: pd.Series, split: int) -> dict:
    valid = signal.notna() & forward.notna()
    rows = []
    for label, mask in (("all", valid), ("in_sample", valid & (np.arange(len(valid)) < split)),
                        ("out_of_sample", valid & (np.arange(len(valid)) >= split))):
        vals = forward[mask & signal.fillna(False)]
        base = forward[mask]
        rows.append({
            "sample": label, "events": int(len(vals)),
            "hit_rate_pct": round(float((vals > 0).mean()*100), 2) if len(vals) else None,
            "avg_net_return_pct": round(float((vals.mean()-COST_BPS/10000)*100), 3) if len(vals) else None,
            "median_gross_return_pct": round(float(vals.median()*100), 3) if len(vals) else None,
            "unconditional_avg_gross_pct": round(float(base.mean()*100), 3) if len(base) else None,
            "excess_vs_unconditional_pp": round(float((vals.mean()-base.mean())*100), 3) if len(vals) and len(base) else None,
        })
    return {"samples": rows}

def _non_overlapping_positions(signal, forward, split, horizon):
    valid = signal.fillna(False).to_numpy(dtype=bool) & forward.notna().to_numpy()
    positions, next_allowed = [], split
    for i in range(split, len(valid)):
        if valid[i] and i >= next_allowed:
            positions.append(i)
            next_allowed = i + horizon
    return positions


def _robust_metric(event_values, baseline_values, cost_bps):
    cost = cost_bps / 10000
    if len(event_values) == 0 or len(baseline_values) == 0:
        return {"events": int(len(event_values)), "cost_bps": cost_bps,
                "hit_rate_pct": None, "false_signal_rate_pct": None,
                "avg_net_return_pct": None, "median_net_return_pct": None,
                "baseline_net_return_pct": None, "excess_net_pp": None}
    net = event_values - cost
    base_net = baseline_values.mean() - cost
    hit = float((net > 0).mean() * 100)
    return {
        "events": int(len(event_values)),
        "hit_rate_pct": round(hit, 2),
        "false_signal_rate_pct": round(100-hit, 2),
        "avg_net_return_pct": round(float(net.mean()*100), 3),
        "median_net_return_pct": round(float(np.median(net)*100), 3),
        "baseline_net_return_pct": round(float(base_net*100), 3),
        "excess_net_pp": round(float((net.mean()-base_net)*100), 3),
        "cost_bps": cost_bps,
    }


def _robust_event_study(d, signals, split):
    n = len(d)
    oos = np.arange(n) >= split
    roc20 = d["proxy_roc20"].to_numpy()
    regimes = {
        "risk_on": roc20 > 0.02,
        "sideways": (roc20 >= -0.02) & (roc20 <= 0.02),
        "risk_off": roc20 < -0.02,
    }
    output = {}
    for h in (1, 2, 3, 5):
        fwd = (d["Close"].shift(-h) / d["Open"].shift(-1) - 1).to_numpy()
        delayed = (d["Close"].shift(-(h+1)) / d["Open"].shift(-2) - 1).to_numpy()
        horizon = {}
        for name, signal in signals.items():
            positions = _non_overlapping_positions(signal, pd.Series(fwd, index=d.index), split, h)
            # Use a fixed, non-overlapping calendar baseline for a fair comparison.
            baseline_positions = [i for i in range(split, n, h) if np.isfinite(fwd[i])]
            baseline = fwd[baseline_positions]
            vals = fwd[positions]
            costs = {str(c): _robust_metric(vals, baseline, c) for c in (20, 30, 50)}
            delayed_positions = _non_overlapping_positions(signal, pd.Series(delayed, index=d.index), split, h)
            delayed_baseline_positions = [i for i in range(split, n, h) if np.isfinite(delayed[i])]
            delayed_metric = _robust_metric(delayed[delayed_positions], delayed[delayed_baseline_positions], 30)
            by_regime = {}
            for regime, regime_mask in regimes.items():
                selected = [i for i in positions if regime_mask[i]]
                regime_base = fwd[[i for i in baseline_positions if regime_mask[i]]]
                by_regime[regime] = _robust_metric(fwd[selected], regime_base, 30)
            annual = {}
            years = sorted(set(d.index[split:].year))
            for year in years:
                event_year = [i for i in positions if d.index[i].year == year]
                base_year = [i for i in baseline_positions if d.index[i].year == year]
                annual[str(year)] = _robust_metric(fwd[event_year], fwd[base_year], 30)
            horizon[name] = {
                "non_overlapping_events": int(len(positions)),
                "cost_sensitivity": costs,
                "one_session_delay": delayed_metric,
                "regimes_30bps": by_regime,
                "annual_oos_30bps": annual,
            }
        output[str(h)] = horizon
    return output


def analyze_one(symbol: str, meta: dict, target: pd.DataFrame, proxy: pd.DataFrame) -> dict:
    if len(target) < MIN_BARS:
        return {"status": "INSUFFICIENT_TARGET_HISTORY", "bars": len(target)}
    if len(proxy) < MIN_BARS:
        return {"status": "INSUFFICIENT_PROXY_HISTORY", "bars": len(target), "proxy_bars": len(proxy)}
    d = build_features(target)
    ctx = _underlying_context(proxy).reindex(d.index).ffill()
    d = d.join(ctx)
    d["PROXY_CONFIRM"] = d["proxy_positive_5d"].fillna(False) & d["proxy_positive_20d"].fillna(False)
    signals = {
        "Squeeze release": d["SQUEEZE_RELEASE"],
        "RSI(2) rebound": d["RSI2_REBOUND"],
        "Williams %R rebound": d["WILLR_REBOUND"],
        "CMF positive and rising": d["CMF_IMPROVING"],
        "RSI bullish divergence": d["RSI_BULL_DIV"],
        "Two-of-five composite": d["ANTICIPATORY_2OF5"],
        "Two-of-five + underlying trend": d["ANTICIPATORY_2OF5"] & d["PROXY_CONFIRM"],
    }
    split = int(len(d)*0.60)
    robust_checks = _robust_event_study(d, signals, split)
    horizons = {}
    for h in (1, 2, 3, 5):
        # Signal at close t; buy next session open; mark at close t+h.
        fwd = d["Close"].shift(-h) / d["Open"].shift(-1) - 1
        horizons[str(h)] = {name: _event_stats(sig, fwd, split) for name, sig in signals.items()}
    last = d.iloc[-1]
    return {
        "status": "OK", "name": meta["name"], "underlying": meta["underlying"],
        "proxy_description": meta["proxy"], "bars": len(d),
        "first_date": str(d.index[0].date()), "last_date": str(d.index[-1].date()),
        "last_close": round(float(last["Close"]), 4),
        "latest_predictor_score": int(last["PREDICTOR_SCORE"]),
        "latest_signals": {k: bool(v.iloc[-1]) for k, v in signals.items()},
        "proxy_roc5_pct": round(float(last["proxy_roc5"]*100), 2) if pd.notna(last["proxy_roc5"]) else None,
        "proxy_roc20_pct": round(float(last["proxy_roc20"]*100), 2) if pd.notna(last["proxy_roc20"]) else None,
        "split_date": str(d.index[split].date()),
        "horizons": horizons,
        "robust_checks": robust_checks,
    }

def main() -> None:
    warnings.filterwarnings("ignore")
    OUT.mkdir(exist_ok=True)
    report = {"generated_utc": pd.Timestamp.now(tz="UTC").isoformat(),
              "status": "RESEARCH_ONLY_NOT_A_TRADING_STRATEGY", "cost_bps_round_trip": COST_BPS,
              "execution": "signal at close t; entry next session open; exit close t+h",
              "method": "5 standalone early-warning events plus 2-of-5 composite; 60/40 chronological split; ETF OHLCV signals with independent underlying-proxy context; forward horizons 1/2/3/5 sessions",
              "universe": {}, "data_audit": []}
    cash = _download_daily(CASH)
    report["cash_benchmark"] = {
        "symbol": CASH, "status": "OK" if len(cash) else "NO_DATA",
        "bars": len(cash), "last_date": str(cash.index[-1].date()) if len(cash) else None,
        "buy_hold_return_pct": round(float((cash.Close.iloc[-1]/cash.Close.iloc[0]-1)*100), 2) if len(cash)>1 else None
    }
    for symbol, meta in UNIVERSE.items():
        try:
            target = _download_daily(symbol)
            proxy = _download_daily(meta["underlying"])
            item = analyze_one(symbol, meta, target, proxy)
            report["universe"][symbol] = item
            report["data_audit"].append({"symbol": symbol, "target_bars": len(target),
                "proxy": meta["underlying"], "proxy_bars": len(proxy), "status": item["status"],
                "last_target_date": str(target.index[-1].date()) if len(target) else None,
                "last_proxy_date": str(proxy.index[-1].date()) if len(proxy) else None})
        except Exception as exc:
            report["universe"][symbol] = {"status": "ERROR", "reason": str(exc)[:240]}
            report["data_audit"].append({"symbol": symbol, "proxy": meta["underlying"], "status": "ERROR",
                                         "reason": str(exc)[:240]})
    (OUT/"fast_rotation_predictive.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str)+"\n", encoding="utf-8")
    pd.DataFrame(report["data_audit"]).to_csv(OUT/"fast_rotation_predictive_audit.csv", index=False)
    print(json.dumps({"generated_utc": report["generated_utc"], "data_audit": report["data_audit"],
                      "cash_benchmark": report["cash_benchmark"]}, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
