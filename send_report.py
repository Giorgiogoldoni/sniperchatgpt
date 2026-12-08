#!/usr/bin/env python3
"""Build and send the SniperChatGPT PAPER operational bulletin.

The report reads only the repository's PAPER state. It never submits broker orders.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import smtplib
import sys
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "data" / "paper_state.json"
SCAN_FILE = ROOT / "data" / "last_scan_report.json"


def read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def num(value, digits=4):
    try:
        return f"{float(value):,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "n/d"


def section(title, rows):
    lines = [title]
    if not rows:
        lines.append("Nessuna operazione PAPER in questa sezione.")
    else:
        lines.extend(rows)
    return "\n".join(lines)


def build_report(state: dict, scan: dict) -> tuple[str, str, str]:
    now = datetime.now(ZoneInfo("Europe/Rome"))
    positions = state.get("positions") or {}
    pending_entries = state.get("pending_entries") or {}
    pending_exits = state.get("pending_exits") or {}
    signals = {x.get("symbol"): x for x in state.get("signals", []) if x.get("symbol")}

    expected = scan.get("expected_last_market_date", "n/d")
    observed = scan.get("observed_last_market_date") or scan.get("last_completed_market_date") or "n/d"
    freshness = scan.get("market_data_freshness", "NON DISPONIBILE")
    stale = freshness != "OK"

    buy_rows = []
    for symbol, pending in sorted(pending_entries.items()):
        signal = signals.get(symbol, {})
        buy_rows.append(
            f"- {symbol} — {signal.get('name', 'strumento non disponibile')} | "
            f"segnale {pending.get('signal_date', signal.get('signal_date', 'n/d'))} | "
            f"close segnale {num(signal.get('close'))} | ATR14 {num(pending.get('atr'))} | "
            f"{signal.get('reason', 'breakout Donchian20 + Walking')}. "
            "Ingresso simulato alla prossima apertura disponibile."
        )

    hold_rows = []
    for symbol, pos in sorted(positions.items()):
        hold_rows.append(
            f"- {symbol} — {pos.get('name', 'n/d')} | entrata {pos.get('entry_date', 'n/d')} "
            f"@ {num(pos.get('entry_price'))} | ultimo close {num(pos.get('latest_close'))} "
            f"({pos.get('latest_price_date', 'n/d')}) | P/L {num(pos.get('unrealized_return_pct'), 2)}% "
            f"| stop {num(pos.get('stop_price'))} | distanza stop {num(pos.get('stop_distance_pct'), 2)}% "
            f"| alert {pos.get('stop_alert', 'n/d')} | sedute {pos.get('holding_sessions', 'n/d')}."
        )

    sell_rows = []
    for symbol, reason in sorted(pending_exits.items()):
        pos = positions.get(symbol, {})
        sell_rows.append(
            f"- {symbol} — {pos.get('name', 'n/d')} | entrata {pos.get('entry_date', 'n/d')} "
            f"@ {num(pos.get('entry_price'))} | ultimo close {num(pos.get('latest_close'))} "
            f"| P/L {num(pos.get('unrealized_return_pct'), 2)}% | motivo: {reason}. "
            "Uscita PAPER simulata alla prossima apertura disponibile."
        )

    status = "DATI OBSOLETI / DA VERIFICARE" if stale else "DATI AGGIORNATI"
    quality = [
        f"- Elaborazione: {now.strftime('%d/%m/%Y %H:%M')} Europe/Rome",
        f"- Ultima seduta attesa: {expected}",
        f"- Ultima seduta osservata: {observed}",
        f"- Stato freschezza: {freshness}",
        f"- Universo: {scan.get('universe_total', 'n/d')} strumenti; "
        f"saltati: {(scan.get('status_counts') or {}).get('SKIPPED', 'n/d')}; "
        f"errori: {(scan.get('status_counts') or {}).get('ERROR', 'n/d')}",
        f"- Posizioni PAPER aperte: {len(positions)}; ingressi pending: {len(pending_entries)}; "
        f"uscite pending: {len(pending_exits)}.",
    ]
    if stale:
        quality.append(
            "- ATTENZIONE: quotazioni/posizioni non sono aggiornate all'ultima seduta attesa. "
            "I prezzi e i rendimenti riportati sono gli ultimi osservati, non prezzi in tempo reale."
        )

    text_parts = [
        "RAPPORTO OPERATIVO SNIPERCHATGPT — PAPER ONLY",
        f"{now.strftime('%d/%m/%Y %H:%M')} Europe/Rome | {status}",
        "Il report deriva esclusivamente da data/paper_state.json. Non vengono inviati ordini reali.",
        section("ACQUISTA — ingressi PAPER in attesa", buy_rows),
        section("MANTIENI — posizioni PAPER aperte", hold_rows),
        section("VENDI — uscite PAPER in attesa", sell_rows),
        "CONTROLLO QUALITÀ DATI",
        *quality,
        "",
        "Nota: ACQUISTA e VENDI indicano esclusivamente simulazioni PAPER alla prossima apertura; "
        "non sono istruzioni né ordini impartiti a un intermediario.",
    ]
    body = "\n\n".join(text_parts)

    rows_html = []
    for title, rows in (
        ("ACQUISTA — ingressi PAPER in attesa", buy_rows),
        ("MANTIENI — posizioni PAPER aperte", hold_rows),
        ("VENDI — uscite PAPER in attesa", sell_rows),
    ):
        lis = "".join(f"<li>{html.escape(x[2:] if x.startswith('- ') else x)}</li>" for x in rows)
        if not lis:
            lis = "<li>Nessuna operazione PAPER in questa sezione.</li>"
        rows_html.append(f"<h2>{html.escape(title)}</h2><ul>{lis}</ul>")
    quality_html = "".join(f"<li>{html.escape(x[2:])}</li>" for x in quality)
    html_body = (
        "<html><body style='font-family:Arial,sans-serif;line-height:1.45'>"
        f"<h1>RAPPORTO OPERATIVO SNIPERCHATGPT — PAPER ONLY</h1>"
        f"<p><b>{now.strftime('%d/%m/%Y %H:%M')} Europe/Rome — {status}</b></p>"
        "<p>Fonte unica: stato PAPER di SniperChatGPT. Nessun ordine reale viene inviato.</p>"
        + "".join(rows_html)
        + "<h2>CONTROLLO QUALITÀ DATI</h2><ul>" + quality_html + "</ul>"
        + "<p><b>Nota:</b> ACQUISTA e VENDI sono simulazioni PAPER alla prossima apertura, "
        "non ordini reali. I prezzi sono gli ultimi osservati, non quotazioni in tempo reale.</p>"
        + "</body></html>"
    )
    subject = f"SniperChatGPT PAPER — {len(pending_entries)} acquisti · {len(positions)} mantenimenti · {len(pending_exits)} vendite"
    return subject, body, html_body


def send(subject: str, body: str, html_body: str):
    user = os.environ.get("EMAIL_USER", "").strip()
    password = os.environ.get("EMAIL_PASS", "").strip()
    recipients = [x.strip() for x in os.environ.get("MAIL_TO", "").split(",") if x.strip()]
    if not user or not password or not recipients:
        raise RuntimeError("Secrets mancanti: configurare EMAIL_USER, EMAIL_PASS e MAIL_TO in GitHub Actions.")
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = ", ".join(recipients)
    msg.set_content(body)
    msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP_SSL(host, port, timeout=30) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg, to_addrs=recipients)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="genera il report senza inviare email")
    args = parser.parse_args()
    state = read_json(STATE_FILE)
    scan = read_json(SCAN_FILE)
    if state.get("paper_only") is not True:
        raise RuntimeError("Stato non PAPER_ONLY: invio rifiutato.")
    subject, body, html_body = build_report(state, scan)
    print(subject)
    print(body)
    if not args.dry_run:
        send(subject, body, html_body)
        print("Email RAPPORTO SNIPERCHATGPT inviata.")
    else:
        print("DRY RUN: nessuna email inviata.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERRORE REPORT EMAIL: {exc}", file=sys.stderr)
        raise
