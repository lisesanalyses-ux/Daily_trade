import json
import os
import smtplib
from email.message import EmailMessage


def main():
    with open("docs/data.json", encoding="utf-8") as f:
        data = json.load(f)

    fresh_count = data.get("fresh_count", 0)
    if fresh_count == 0:
        print("STOP: fresh_count == 0, e-mail se neodesílá.")
        return

    items = data.get("items", [])
    fresh_items = [r for r in items if str(r.get("Cerstva_data", "")).lower() == "true"]
    stale_items = [r for r in items if str(r.get("Cerstva_data", "")).lower() != "true"]

    lines = [
        f"Vygenerováno (UTC): {data.get('generated_at')}",
        f"Zdrojový CSV: {data.get('source_csv')}",
        f"Čerstvá data: {fresh_count} / {data.get('total_count', len(items))}",
        "",
        "Aktivní signály (pouze čerstvá data):",
    ]
    for r in fresh_items:
        lines.append(
            f"- {r.get('Aktivum')} | {r.get('Smer')} | Cena: {r.get('Cena')} | "
            f"SL: {r.get('SL')} | TP: {r.get('TP')} | R:R: {r.get('RR')} | Zdroj: {r.get('Zdroj')}"
        )

    if stale_items:
        lines.append("")
        lines.append("Položky ve filtru / nečerstvé (neodesláno):")
        for r in stale_items:
            lines.append(f"- {r.get('Aktivum')} | Datum_dat: {r.get('Datum_dat')} | Zdroj: {r.get('Zdroj')}")

    msg = EmailMessage()
    msg["Subject"] = f"Daily_trade – signály ({data.get('generated_at', '')[:10]})"
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = os.environ["ALERT_TO"]
    msg.set_content("\n".join(lines))

    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(host, port) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
        smtp.send_message(msg)

    print("E-mail úspěšně odeslán.")


if __name__ == "__main__":
    main()
