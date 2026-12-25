from __future__ import annotations

from datetime import datetime, timezone
import email.message
import hashlib
import json
import os
from pathlib import Path
import smtplib
import time
from typing import Any

DATA_JSON = Path("docs/data.json")
SENT_LOG_JSON = Path("data_logs/sent_signals.json")


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _snapshot_key(data: dict[str, Any]) -> str:
    source_file = str(data.get("source_file") or "")
    updated_at = str(data.get("updated_at") or "")
    signals = data.get("signals") or []
    digest_src = json.dumps(
        {"source_file": source_file, "updated_at": updated_at, "signals": signals},
        ensure_ascii=False,
        sort_keys=True,
    )
    digest = hashlib.sha256(digest_src.encode("utf-8")).hexdigest()[:12]
    return f"{source_file}|{updated_at}|{digest}"


def _build_email_body(data: dict[str, Any]) -> tuple[str, str]:
    source_file = str(data.get("source_file") or "—")
    updated_at = str(data.get("updated_at") or "—")
    opp_count = data.get("opportunities_count", 0)
    val_count = data.get("undervalued_count", 0)
    risk_budget = data.get("risk_budget") or {}
    planned_r = risk_budget.get("planned_total_r", 0.0)
    cap_r = risk_budget.get("daily_cap_r", 2.5)

    subject = f"Trade Plan ({source_file}) – {opp_count} signálů, {planned_r}/{cap_r}R"

    lines = [
        "Trade Plan Dashboard – denní přehled",
        f"Aktualizováno: {updated_at}",
        f"Zdrojový log: {source_file}",
        f"Aktivní signály: {opp_count} | Podhodnocené: {val_count}",
        f"Rozpočet rizika: {planned_r}R / {cap_r}R",
        "",
    ]

    for s in data.get("signals") or []:
        symbol = s.get("symbol", "?")
        action = s.get("action", "—")
        basket = s.get("basket_label") or s.get("basket") or "—"
        pos_r = s.get("position_r", 0.0)
        zone = s.get("entry_zone", "—")
        sl = s.get("stop_loss", "—")
        tp = s.get("take_profit", "—")
        rr = s.get("rr", "—")
        lines.append(
            f"- {symbol}: {action} | Koš: {basket} | R: {pos_r}R | "
            f"Zóna: {zone} | SL: {sl} | TP: {tp} | R:R: {rr}"
        )

    lines.extend(
        [
            "",
            "Texty a vizuální prvky vznikly ve spolupráci s Gemini AI.",
        ]
    )
    return subject, "\n".join(lines)


def _send_smtp(
    host: str,
    port: int,
    user: str,
    password: str,
    msg: email.message.EmailMessage,
    retries: int = 3,
) -> None:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            if port == 465:
                with smtplib.SMTP_SSL(host, port, timeout=20) as smtp:
                    smtp.ehlo()
                    smtp.login(user, password)
                    smtp.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=20) as smtp:
                    smtp.ehlo()
                    smtp.starttls()
                    smtp.ehlo()
                    smtp.login(user, password)
                    smtp.send_message(msg)
            return
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPException, OSError) as exc:
            last_err = exc
            print(f"SMTP pokus {attempt}/{retries} selhal ({host}:{port}): {type(exc).__name__}: {exc}")
            if attempt < retries:
                time.sleep(2 * attempt)
    raise RuntimeError(f"Nepodařilo se odeslat e-mail po {retries} pokusech.") from last_err


def main() -> None:
    if not DATA_JSON.exists():
        print(f"Soubor {DATA_JSON} neexistuje, e-mail se neposílá.")
        return

    data = _load_json(DATA_JSON, {})
    if not isinstance(data, dict) or not data.get("signals"):
        print("docs/data.json neobsahuje žádné signály, e-mail se neposílá.")
        return

    key = _snapshot_key(data)
    sent_log = _load_json(SENT_LOG_JSON, {"sent": []})
    sent_entries: list[dict[str, Any]] = sent_log.get("sent") if isinstance(sent_log, dict) else []
    force_resend = os.environ.get("FORCE_EMAIL_RESEND", "").strip().lower() in {"1", "true", "yes"}

    if not force_resend and any(entry.get("key") == key for entry in sent_entries):
        print(f"Snapshot již byl odeslán ({key}), duplicitní e-mail přeskočen.")
        return

    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    smtp_port = int(os.environ.get("SMTP_PORT", "587").strip() or "587")
    smtp_user = os.environ.get("SMTP_USER", "").strip()
    smtp_pass = os.environ.get("SMTP_PASS", "").strip()
    mail_to = os.environ.get("MAIL_TO", smtp_user).strip()
    mail_from = os.environ.get("MAIL_FROM", smtp_user).strip()
    fail_on_error = os.environ.get("FAIL_ON_EMAIL_ERROR", "0").strip().lower() in {"1", "true", "yes"}

    if not (smtp_host and smtp_user and smtp_pass and mail_to):
        print("Chybí SMTP konfigurace (SMTP_HOST/SMTP_USER/SMTP_PASS/MAIL_TO), odeslání přeskočeno.")
        return

    subject, body = _build_email_body(data)
    msg = email.message.EmailMessage()
    msg["Subject"] = subject
    msg["From"] = mail_from
    msg["To"] = mail_to
    msg.set_content(body)

    try:
        _send_smtp(smtp_host, smtp_port, smtp_user, smtp_pass, msg, retries=3)
    except Exception as exc:
        print(f"Varování: odeslání e-mailu selhalo: {exc}")
        if fail_on_error:
            raise
        return

    sent_entries.append(
        {
            "key": key,
            "source_file": data.get("source_file", ""),
            "updated_at": data.get("updated_at", ""),
            "sent_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    )
    sent_log = {"sent": sent_entries[-200:]}
    _save_json(SENT_LOG_JSON, sent_log)
    print(f"E-mail odeslán a zalogován ({key}).")


if __name__ == "__main__":
    main()
