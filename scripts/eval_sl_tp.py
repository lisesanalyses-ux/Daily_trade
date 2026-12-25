from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
import pandas as pd

LOGS_DIR = Path("data_logs")
OUT_JSON = Path("docs/data.json")
TARGET_RR = 1.5
UNDERVALUED_DISCOUNT_MIN = 15.0


def _to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or "").strip().lower() in {"1", "true", "yes", "ano"}


def _to_float(val: Any) -> float | None:
    if val in (None, "", "—", "nan", "NaN"):
        return None
    try:
        return float(str(val).replace(",", ".").replace("%", "").strip())
    except (TypeError, ValueError):
        return None


def _round_price(symbol: str, value: float | None) -> float | None:
    if value is None:
        return None
    if symbol == "EUR/USD":
        return round(value, 4)
    if symbol == "Crude Oil":
        return round(value, 3)
    return round(value, 2)


def _compute_score(
    is_macro: bool,
    fresh: bool,
    rr: float | None,
    discount: float | None,
    pe: float | None,
    pb: float | None,
) -> int:
    if not fresh or is_macro:
        return 30
    score = 60
    if rr is not None and rr >= 1.5:
        score += 20
    if (discount is not None and discount >= UNDERVALUED_DISCOUNT_MIN) or (
        pe is not None and pe <= 15.0 and pb is not None and pb <= 2.0
    ):
        score += 20
    return min(score, 100)


def build_signal(row: dict[str, Any]) -> dict[str, Any]:
    symbol = str(row.get("Aktivum") or row.get("symbol") or "UNKNOWN").strip()
    regime = str(row.get("Kos") or row.get("regime") or "").strip().upper()
    is_macro = regime == "MACRO_FILTER"
    fresh = _to_bool(row.get("Cerstva_data") if "Cerstva_data" in row else row.get("fresh"))

    price = _to_float(row.get("Cena") or row.get("price"))
    dist_sl_pct = _to_float(row.get("Dist_SL_pct"))
    dist_tp_pct = _to_float(row.get("Dist_TP_pct"))
    rsi14 = _to_float(row.get("RSI14") or row.get("rsi14"))
    pe = _to_float(row.get("PE") or row.get("pe"))
    pb = _to_float(row.get("PB") or row.get("pb"))
    discount = _to_float(row.get("Sleva_pct") or row.get("discount_pct"))

    # Výpočet směru, vstupní zóny, SL, TP a R:R
    entry_low: float | None = None
    entry_high: float | None = None
    sl: float | None = None
    tp: float | None = None
    rr: float | None = None

    if is_macro:
        side = "WAIT"
        data_status = "MACRO_FILTER_FRESH" if fresh else "STALE_DATA"
        when_label = "Vynechat (makro filtr)" if fresh else "Vynechat (nečerstvá data)"
    elif not fresh:
        side = "WAIT"
        data_status = "STALE_DATA"
        when_label = "Vynechat (nečerstvá data)"
    else:
        data_status = "FRESH"
        is_short = "BEAR" in regime or "SHORT" in regime
        side = "SHORT" if is_short else "LONG"

        if price is not None:
            entry_low = _round_price(symbol, price * 0.996)
            entry_high = _round_price(symbol, price * 1.004)
            when_label = f"Dnes / nejbližší seance v pásmu {entry_low}–{entry_high}"
        else:
            when_label = "Čeká na platnou cenu"

        sl_long = _to_float(row.get("SL_long"))
        sl_short = _to_float(row.get("SL_short"))

        if is_short:
            sl = sl_short if sl_short is not None else (
                price * (1 + dist_sl_pct / 100.0) if price and dist_sl_pct else None
            )
            tp = sl_long if sl_long is not None else (
                price * (1 - dist_tp_pct / 100.0) if price and dist_tp_pct else None
            )
            if price is not None and sl is not None and tp is not None and (sl - price) > 0:
                rr = round((price - tp) / (sl - price), 2)
        else:
            sl = sl_long if sl_long is not None else (
                price * (1 - dist_sl_pct / 100.0) if price and dist_sl_pct else None
            )
            tp = sl_short if sl_short is not None else (
                price * (1 + dist_tp_pct / 100.0) if price and dist_tp_pct else None
            )
            if price is not None and sl is not None and tp is not None and (price - sl) > 0:
                rr = round((tp - price) / (price - sl), 2)

        if rr is None and dist_sl_pct and dist_tp_pct and dist_sl_pct > 0:
            rr = round(max(dist_tp_pct / dist_sl_pct, TARGET_RR), 2)

        sl = _round_price(symbol, sl)
        tp = _round_price(symbol, tp)

    is_undervalued = bool(
        (discount is not None and discount >= UNDERVALUED_DISCOUNT_MIN)
        or (pe is not None and pe <= 15.0 and pb is not None and pb <= 2.0)
    )
    score = _compute_score(is_macro, fresh, rr, discount, pe, pb)

    return {
        "symbol": symbol,
        "regime": regime,
        "is_macro_filter": is_macro,
        "fresh": fresh,
        "data_status": data_status,
        "side": side,
        "price": _round_price(symbol, price),
        "entry_low": entry_low,
        "entry_high": entry_high,
        "sl": sl,
        "tp": tp,
        "rr": rr,
        "score": score,
        "rsi14": round(rsi14, 1) if rsi14 is not None else None,
        "pe": round(pe, 2) if pe is not None else None,
        "pb": round(pb, 2) if pb is not None else None,
        "discount_pct": round(discount, 1) if discount is not None else None,
        "is_undervalued": is_undervalued,
        "when_label": when_label,
        "bar_date": str(row.get("Datum_baru") or row.get("Datum_dat") or ""),
    }


def main() -> None:
    snaps = sorted([p for p in LOGS_DIR.glob("trade_orders_*.csv") if p.stat().st_size > 0])
    if not snaps:
        raise FileNotFoundError("V data_logs/ nebyl nalezen žádný trade_orders_*.csv snapshot.")

    latest_snap = snaps[-1]
    df = pd.read_csv(latest_snap, sep=None, engine="python")
    df = df.astype(object).where(pd.notna(df), "")

    signals = [build_signal(r.to_dict()) for _, r in df.iterrows()]
    opportunities_count = sum(1 for s in signals if s["fresh"] and not s["is_macro_filter"] and s["side"] in {"LONG", "SHORT"})
    undervalued_count = sum(1 for s in signals if s["is_undervalued"])
    macro_count = sum(1 for s in signals if s["data_status"] == "MACRO_FILTER_FRESH")
    stale_count = sum(1 for s in signals if s["data_status"] == "STALE_DATA")

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_file": latest_snap.name,
        "total_count": len(signals),
        "opportunities_count": opportunities_count,
        "undervalued_count": undervalued_count,
        "macro_filter_count": macro_count,
        "stale_count": stale_count,
        "signals": signals,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"Vygenerováno {OUT_JSON} z {latest_snap.name}: "
        f"{opportunities_count} aktivních, {macro_count} makro filtr, "
        f"{stale_count} stale, {undervalued_count} podhodnocených."
    )


if __name__ == "__main__":
    main()
