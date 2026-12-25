from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
from typing import Any

DATA_LOGS_DIR = Path("data_logs")
DOCS_DATA_JSON = Path("docs/data.json")
OUTPUT_JSON = DATA_LOGS_DIR / "seasonality_stats.json"

MIN_SAMPLES = 20  # Pod tímto počtem je vzorek jen informační (mult = 1.0)


def _parse_date(value: Any) -> datetime | None:
    if not value:
        return None
    s = str(value).strip()
    if not s:
        return None
    for fmt in (
        "%Y-%m-%d",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%d %H:%M:%S",
        "%d.%m.%Y",
    ):
        try:
            return datetime.strptime(s[:26], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", ".").strip())
    except ValueError:
        return None


def _collect_records_from_csvs() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not DATA_LOGS_DIR.exists():
        return records

    import csv

    for csv_path in sorted(DATA_LOGS_DIR.glob("trade_orders_*.csv")):
        try:
            with csv_path.open("r", encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    symbol = (row.get("symbol") or row.get("ticker") or "").strip().upper()
                    if not symbol:
                        continue
                    dt = (
                        _parse_date(row.get("date"))
                        or _parse_date(row.get("timestamp"))
                        or _parse_date(row.get("created_at"))
                        or _parse_date(csv_path.stem.replace("trade_orders_", ""))
                    )
                    if dt is None:
                        continue
                    side = (row.get("action") or row.get("side") or "UNKNOWN").strip().upper()
                    basket = (row.get("basket") or "OTHER").strip().upper()
                    metric = (
                        _to_float(row.get("pnl_r"))
                        ?? _to_float(row.get("realized_r"))
                        ?? _to_float(row.get("return_pct"))
                        ?? _to_float(row.get("pnl"))
                    )
                    records.append(
                        {
                            "symbol": symbol,
                            "side": side,
                            "basket": basket,
                            "month": dt.month,
                            "weekday": dt.weekday(),  # 0=Po .. 6=Ne
                            "metric": metric,
                            "source": csv_path.name,
                        }
                    )
        except OSError:
            continue
    return records


def _collect_records_from_docs_json() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not DOCS_DATA_JSON.exists():
        return records
    try:
        payload = json.loads(DOCS_DATA_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return records

    dt = _parse_date(payload.get("updated_at")) or datetime.now(timezone.utc)
    for s in payload.get("signals") or []:
        symbol = str(s.get("symbol") or "").strip().upper()
        if not symbol:
            continue
        metric = _to_float(s.get("rr")) or _to_float(s.get("position_r"))
        records.append(
            {
                "symbol": symbol,
                "side": str(s.get("action") or "UNKNOWN").strip().upper(),
                "basket": str(s.get("basket") or "OTHER").strip().upper(),
                "month": dt.month,
                "weekday": dt.weekday(),
                "metric": metric,
                "source": DOCS_DATA_JSON.name,
            }
        )
    return records


def _summarize_bucket(values: list[float]) -> dict[str, Any]:
    n = len(values)
    if n == 0:
        return {
            "n": 0,
            "win_rate": None,
            "median": None,
            "bias": "NEUTRAL",
            "mult": 1.0,
            "reliable": False,
        }

    wins = sum(1 for v in values if v > 0)
    win_rate = round(wins / n, 4)
    median_val = round(float(statistics.median(values)), 4)
    reliable = n >= MIN_SAMPLES

    if not reliable:
        bias = "NEUTRAL"
        mult = 1.0
    elif median_val > 0 and win_rate >= 0.55:
        bias = "FAVORABLE"
        mult = 1.1
    elif median_val < 0 and win_rate <= 0.45:
        bias = "HEADWIND"
        mult = 0.8
    else:
        bias = "NEUTRAL"
        mult = 1.0

    return {
        "n": n,
        "win_rate": win_rate,
        "median": median_val,
        "bias": bias,
        "mult": mult,
        "reliable": reliable,
    }


def main() -> None:
    records = _collect_records_from_csvs()
    source_mode = "csv_logs"
    if not records:
        records = _collect_records_from_docs_json()
        source_mode = "docs_data_json_fallback"

    by_symbol_month: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_basket_weekday: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    for r in records:
        metric = r.get("metric")
        if metric is None:
            continue
        by_symbol_month[r["symbol"]][str(r["month"])].append(metric)
        by_basket_weekday[r["basket"]][str(r["weekday"])].append(metric)

    output = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_mode": source_mode,
        "min_samples": MIN_SAMPLES,
        "total_records_seen": len(records),
        "by_symbol_month": {
            sym: {m: _summarize_bucket(vals) for m, vals in sorted(months.items())}
            for sym, months in sorted(by_symbol_month.items())
        },
        "by_basket_weekday": {
            basket: {wd: _summarize_bucket(vals) for wd, vals in sorted(days.items())}
            for basket, days in sorted(by_basket_weekday.items())
        },
        "colophon": "Texty a vizuální prvky vznikly ve spolupráci s Gemini AI.",
    }

    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(
        f"Uloženo {OUTPUT_JSON} ({source_mode}, záznamů: {len(records)}, "
        f"symbolů: {len(output['by_symbol_month'])})."
    )


if __name__ == "__main__":
    main()
