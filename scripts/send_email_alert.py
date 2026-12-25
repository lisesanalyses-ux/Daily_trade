import json
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Any


def parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return False
    return str(val).strip().lower() in {"1", "true", "yes", "ano", "ok"}


def classify_signal(sig: dict[str, Any]) -> str:
    fresh = parse_bool(sig["fresh"] if "fresh" in sig else sig.get("Cerstva_data"))
    regime = str(sig.get("regime") or sig.get("Rezim") or "").strip().upper()
    signal_txt = str(sig.get("signal") or sig.get("Signal") or sig.get("Smer") or "").strip().upper()

    is_macro = regime == "MACRO_FILTER" or "MACRO_FILTER" in signal_txt or "FILTR" in signal_txt
    if not fresh:
        return "STALE_DATA"
    if is_macro:
        return "MACRO_FILTER_FRESH"
    return "ACTIVE_FRESH"


def fmt_num(val: Any, dec: int = 2) -> str:
    if val is None or val == "" or str(val) == "—":
        return "—"
    try:
        return f"{float(val):.{dec}f}"
    except (TypeError, ValueError):
        return str(val)


def fmt_entry(sig: dict[str, Any]) -> str:
    lo = sig.get("entry_low")
    hi = sig.get("entry_high")
    if lo not in (None, "", "—") and hi not in (None, "", "—"):
        return f"{fmt_num(lo, 2)}–{fmt_num(hi, 2)}"
    return fmt_num(sig.get("price") or sig.get("Cena"), 2)


def fmt_metrics(sig: dict[str, Any]) -> str:
    parts = [
        f"R:R {fmt_num(sig.get('rr') or sig.get('RR'), 2)}",
        f"Skóre {fmt_num(sig.get('score') or sig.get('Skore'), 0)}",
    ]
    pe = sig.get("pe") if "pe" in sig else sig.get("P/E")
    pb = sig.get("pb") if "pb" in sig else sig.get("P/B")
    disc = sig.get("discount_pct") if "discount_pct" in sig else sig.get("Sleva")

    if pe not in (None, "", "—"):
        parts.append(f"P/E {fmt_num(pe, 1)}")
    if pb not in (None, "", "—"):
        parts.append(f"P/B {fmt_num(pb, 2)}")
    if disc not in (None, "", "—"):
        parts.append(f"Sleva {fmt_num(disc, 0)}%")
    return ", ".join(parts)


def main() -> None:
    path = Path("docs/data.json")
    if not path.exists():
        print("SKIP: docs/data.json neexistuje.")
        return

    data = json.loads(path.read_text(encoding="utf-8"))
    signals = data.get("signals", [])
    if not signals:
        print("SKIP: docs/data.json neobsahuje žádné signály.")
        return

    active_fresh: list[dict[str, Any]] = []
    macro_fresh: list[dict[str, Any]] = []
    stale_items: list[dict[str, Any]] = []

    for sig in signals:
        bucket = classify_signal(sig)
        if bucket == "ACTIVE_FRESH":
            active_fresh.append(sig)
        elif bucket == "MACRO_FILTER_FRESH":
            macro_fresh.append(sig)
        else:
            stale_items.append(sig)

    # Tvrdá pojistka: e-mail se posílá jen při alespoň jednom čerstvém aktivním signálu
    if not active_fresh:
        print(
            f"STOP: 0 aktivních signálů s čerstvými daty "
            f"(macro_filter_fresh={len(macro_fresh)}, stale={len(stale_items)})."
        )
        return

    source_file = data.get("source_file", "neznámý")
    generated_at = data.get("generated_at", "")

    lines = [
        f"Zdrojový soubor: {source_file}",
        f"Vygenerováno (UTC): {generated_at or 'neuvedeno'}",
        f"Souhrn: aktivní={len(active_fresh)} | makro_filtr(fresh)={len(macro_fresh)} | nečerstvé={len(stale_items)}",
        "",
        "Aktivní signály (čerstvá data, mimo makro filtr):",
    ]
    for s in active_fresh:
        symbol = s.get("symbol") or s.get("Aktivum") or "UNKNOWN"
        side = s.get("side") or s.get("Smer") or "-"
        entry = fmt_entry(s)
        sl = fmt_num(s.get("sl") or s.get("SL"), 2)
        tp = fmt_num(s.get("tp") or s.get("TP"), 2)
        metrics = fmt_metrics(s)
        lines.append(f"- {symbol} | {side} | Vstup: {entry} | SL: {sl} | TP: {tp} | {metrics}")

    if macro_fresh:
        lines.append("")
        lines.append("Makro filtr (data čerstvá, vyřazeno režimem MACRO_FILTER):")
        for s in macro_fresh:
            symbol = s.get("symbol") or s.get("Aktivum") or "UNKNOWN"
            regime = s.get("regime") or s.get("Rezim") or "MACRO_FILTER"
            lines.append(f"- {symbol} | {regime} | Skóre: {fmt_num(s.get('score') or s.get('Skore'), 0)}")

    if stale_items:
        lines.append("")
        lines.append("Nečerstvá data (neodesláno k exekuci):")
        for s in stale_items:
            symbol = s.get("symbol") or s.get("Aktivum") or "UNKNOWN"
            dt = s.get("data_date") or s.get("Datum_dat") or "-"
            lines.append(f"- {symbol} | Datum_dat: {dt}")

    lines.append("")
    lines.append("Texty a vizuální prvky vznikly ve spolupráci s Gemini AI.")

    msg = EmailMessage()
    msg["Subject"] = f"Daily_trade – {len(active_fresh)} signálů ({source_file})"
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = os.environ["ALERT_TO"]
    msg.set_content("\n".join(lines))

    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(host, port) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
        smtp.send_message(msg)

    print(f"E-mail odeslán ({len(active_fresh)} aktivních signálů).")


if __name__ == "__main__":
    main()
