import json
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path


def is_fresh(sig: dict) -> bool:
    if "fresh" in sig:
        return bool(sig.get("fresh"))
    return str(sig.get("Cerstva_data", "")).strip().lower() == "true"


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

    fresh_items = [s for s in signals if is_fresh(s)]
    stale_items = [s for s in signals if not is_fresh(s)]

    if not fresh_items:
        print("STOP: fresh_count == 0, e-mail se neodesílá.")
        return

    source_file = data.get("source_file", "neznámý")
    generated_at = data.get("generated_at", "")

    lines = [
        f"Zdrojový soubor: {source_file}",
        f"Vygenerováno: {generated_at or 'neuvedeno'}",
        f"Čerstvá data: {len(fresh_items)} / {len(signals)}",
        "",
        "Aktivní signály (fresh=true):",
    ]
    for s in fresh_items:
        symbol = s.get("symbol") or s.get("Aktivum") or "UNKNOWN"
        side = s.get("side") or s.get("Smer") or "-"
        price = s.get("price") or s.get("Cena") or "-"
        sl = s.get("sl") or s.get("SL") or "-"
        tp = s.get("tp") or s.get("TP") or "-"
        rr = s.get("rr") or s.get("RR") or "-"
        lines.append(f"- {symbol} | {side} | Cena: {price} | SL: {sl} | TP: {tp} | R:R: {rr}")

    if stale_items:
        lines.append("")
        lines.append("Položky ve filtru / nečerstvé (neodesláno k exekuci):")
        for s in stale_items:
            symbol = s.get("symbol") or s.get("Aktivum") or "UNKNOWN"
            date_val = s.get("date") or s.get("Datum_dat") or "-"
            lines.append(f"- {symbol} | Datum: {date_val}")

    msg = EmailMessage()
    msg["Subject"] = f"Daily_trade – signály ({source_file})"
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = os.environ["ALERT_TO"]
    msg.set_content("\n".join(lines))

    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(host, port) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
        smtp.send_message(msg)

    print(f"E-mail odeslán ({len(fresh_items)} čerstvých signálů).")


if __name__ == "__main__":
    main()
