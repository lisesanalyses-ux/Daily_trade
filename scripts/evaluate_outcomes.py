from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

JOURNAL_PATH = Path("data_logs/signals_journal.csv")
DATA_JSON_PATH = Path("docs/data.json")
PERF_JSON_PATH = Path("docs/performance.json")

FIELDNAMES = [
    "signal_id",
    "created_date",
    "source_file",
    "symbol",
    "ticker",
    "side",
    "regime",
    "fresh_at_entry",
    "entry_low",
    "entry_high",
    "sl",
    "tp",
    "rr",
    "score",
    "status",
    "filled_date",
    "closed_date",
    "exit_price",
    "realized_r",
    "max_days",
    "notes",
]


def to_float(val: Any) -> float | None:
    if val in (None, "", "—"):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def load_journal() -> list[dict[str, str]]:
    if not JOURNAL_PATH.exists():
        return []
    with JOURNAL_PATH.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def save_journal(rows: list[dict[str, str]]) -> None:
    JOURNAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = JOURNAL_PATH.with_suffix(".csv.tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in FIELDNAMES})
    tmp_path.replace(JOURNAL_PATH)


def append_new_signals(rows: list[dict[str, str]]) -> int:
    if not DATA_JSON_PATH.exists():
        return 0
    payload = json.loads(DATA_JSON_PATH.read_text(encoding="utf-8"))
    source_file = str(payload.get("source_file", ""))
    date_tag = (payload.get("generated_at") or datetime.now(timezone.utc).isoformat())[:10]
    date_compact = date_tag.replace("-", "")
    existing_ids = {r["signal_id"] for r in rows}
    added = 0

    for sig in payload.get("signals", []):
        if not bool(sig.get("fresh")):
            continue
        regime = str(sig.get("regime") or "").upper()
        if regime == "MACRO_FILTER":
            continue
        side = str(sig.get("side") or sig.get("Smer") or "").upper()
        if side not in {"LONG", "SHORT"}:
            continue

        sl = to_float(sig.get("sl") or sig.get("SL"))
        tp = to_float(sig.get("tp") or sig.get("TP"))
        if sl is None or tp is None:
            continue

        symbol = str(sig.get("symbol") or sig.get("Aktivum") or "UNKNOWN")
        slug = symbol.upper().replace(" ", "_").replace("/", "_")
        signal_id = f"{date_compact}_{slug}_{side}"
        if signal_id in existing_ids:
            continue

        entry_low = to_float(sig.get("entry_low"))
        entry_high = to_float(sig.get("entry_high"))
        price = to_float(sig.get("price") or sig.get("Cena"))
        if entry_low is None and price is not None:
            entry_low = entry_high = price

        rows.append(
            {
                "signal_id": signal_id,
                "created_date": date_tag,
                "source_file": source_file,
                "symbol": symbol,
                "ticker": str(sig.get("ticker") or ""),
                "side": side,
                "regime": regime,
                "fresh_at_entry": "true",
                "entry_low": "" if entry_low is None else str(entry_low),
                "entry_high": "" if entry_high is None else str(entry_high),
                "sl": str(sl),
                "tp": str(tp),
                "rr": str(to_float(sig.get("rr") or sig.get("RR")) or ""),
                "score": str(to_float(sig.get("score") or sig.get("Skore")) or ""),
                "status": "OPEN",
                "filled_date": "",
                "closed_date": "",
                "exit_price": "",
                "realized_r": "",
                "max_days": "10",
                "notes": "",
            }
        )
        existing_ids.add(signal_id)
        added += 1

    return added


def load_latest_ohlc() -> dict[str, dict[str, Any]]:
    ohlc_files = sorted(Path("data_logs").glob("ohlc_*.csv"))
    if not ohlc_files:
        return {}

    latest_path = ohlc_files[-1]
    latest_prices: dict[str, dict[str, Any]] = {}

    with latest_path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            symbol = str(row.get("symbol") or row.get("Aktivum") or "").strip()
            if not symbol:
                continue
            close = to_float(row.get("close"))
            if close is None:
                continue
            open_px = to_float(row.get("open"))
            high = to_float(row.get("high"))
            low = to_float(row.get("low"))
            bar_date = str(row.get("date") or "").strip()
            source_type = str(row.get("source_type") or "CLOSE_ONLY").strip().upper()
            latest_prices[symbol] = {
                "date": bar_date,
                "open": open_px if open_px is not None else close,
                "high": high if high is not None else max(close, open_px or close),
                "low": low if low is not None else min(close, open_px or close),
                "close": close,
                "source_type": source_type,
            }

    return latest_prices


def _append_note(row: dict[str, str], note: str) -> None:
    existing = [x.strip() for x in (row.get("notes") or "").split(";") if x.strip()]
    if note not in existing:
        existing.append(note)
        row["notes"] = "; ".join(existing)


def evaluate_open_rows(rows: list[dict[str, str]], latest_prices: dict[str, dict[str, Any]]) -> None:
    today = datetime.now(timezone.utc).date()

    for row in rows:
        if row.get("status") != "OPEN":
            continue

        symbol = row["symbol"]
        bar = latest_prices.get(symbol)
        created = datetime.fromisoformat(row["created_date"]).date()
        age_days = (today - created).days
        max_days = int(to_float(row.get("max_days")) or 10)

        sl = to_float(row.get("sl"))
        tp = to_float(row.get("tp"))
        rr = to_float(row.get("rr")) or 1.0
        entry_low = to_float(row.get("entry_low"))
        entry_high = to_float(row.get("entry_high"))
        side = row.get("side")

        if bar is not None:
            low = float(bar["low"])
            high = float(bar["high"])
            close = float(bar["close"])
            bar_date = str(bar.get("date") or today.isoformat())
            if str(bar.get("source_type") or "") == "CLOSE_ONLY":
                _append_note(row, "CLOSE_ONLY_FALLBACK")

            touched_zone = True
            if entry_low is not None and entry_high is not None:
                touched_zone = low <= entry_high and high >= entry_low

            if touched_zone and not row.get("filled_date"):
                row["filled_date"] = bar_date

            if row.get("filled_date") and sl is not None and tp is not None:
                if side == "LONG":
                    hit_sl = low <= sl
                    hit_tp = high >= tp
                    if hit_sl and hit_tp:
                        row["status"] = "HIT_SL"
                        row["closed_date"] = bar_date
                        row["exit_price"] = str(sl)
                        row["realized_r"] = "-1.0"
                        _append_note(row, "AMBIGUOUS_SAME_BAR_SL_TP")
                    elif hit_tp:
                        row["status"] = "HIT_TP"
                        row["closed_date"] = bar_date
                        row["exit_price"] = str(tp)
                        row["realized_r"] = str(rr)
                    elif hit_sl:
                        row["status"] = "HIT_SL"
                        row["closed_date"] = bar_date
                        row["exit_price"] = str(sl)
                        row["realized_r"] = "-1.0"
                elif side == "SHORT":
                    hit_sl = high >= sl
                    hit_tp = low <= tp
                    if hit_sl and hit_tp:
                        row["status"] = "HIT_SL"
                        row["closed_date"] = bar_date
                        row["exit_price"] = str(sl)
                        row["realized_r"] = "-1.0"
                        _append_note(row, "AMBIGUOUS_SAME_BAR_SL_TP")
                    elif hit_tp:
                        row["status"] = "HIT_TP"
                        row["closed_date"] = bar_date
                        row["exit_price"] = str(tp)
                        row["realized_r"] = str(rr)
                    elif hit_sl:
                        row["status"] = "HIT_SL"
                        row["closed_date"] = bar_date
                        row["exit_price"] = str(sl)
                        row["realized_r"] = "-1.0"

        if row.get("status") == "OPEN" and age_days >= max_days:
            row["status"] = "EXPIRED"
            row["closed_date"] = today.isoformat()
            if bar is not None:
                row["exit_price"] = str(bar["close"])
            row["realized_r"] = "0.0"


def write_performance(rows: list[dict[str, str]]) -> None:
    closed = [r for r in rows if r.get("status") in {"HIT_TP", "HIT_SL"}]
    wins = sum(1 for r in closed if r.get("status") == "HIT_TP")
    losses = sum(1 for r in closed if r.get("status") == "HIT_SL")
    r_values = [to_float(r.get("realized_r")) for r in rows if to_float(r.get("realized_r")) is not None]

    by_side: dict[str, dict[str, Any]] = {}
    for side in ("LONG", "SHORT"):
        sub = [r for r in closed if r.get("side") == side]
        sub_wins = sum(1 for r in sub if r.get("status") == "HIT_TP")
        by_side[side] = {
            "closed_trades": len(sub),
            "wins": sub_wins,
            "win_rate": round(sub_wins / len(sub), 4) if sub else None,
        }

    summary = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total_logged": len(rows),
        "open_count": sum(1 for r in rows if r.get("status") == "OPEN"),
        "expired_count": sum(1 for r in rows if r.get("status") == "EXPIRED"),
        "closed_trades": len(closed),
        "wins": wins,
        "losses": losses,
        "win_rate": round(wins / len(closed), 4) if closed else None,
        "expectancy_r": round(sum(r_values) / len(r_values), 4) if r_values else None,
        "by_side": by_side,
    }

    PERF_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    PERF_JSON_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    rows = load_journal()
    added = append_new_signals(rows)
    latest_prices = load_latest_ohlc()
    evaluate_open_rows(rows, latest_prices)
    save_journal(rows)
    write_performance(rows)
    print(
        f"Journal aktualizován: +{added} nových signálů, "
        f"OHLC symbolů: {len(latest_prices)}, celkem {len(rows)} záznamů."
    )


if __name__ == "__main__":
    main()
