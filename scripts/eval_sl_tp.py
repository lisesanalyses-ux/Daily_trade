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
UNDERVALUED_PE_MAX = 15.0
UNDERVALUED_PB_MAX = 2.0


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


def evaluate_undervalued(
    discount_pct: float | None,
    pe: float | None,
    pb: float | None,
) -> tuple[bool, str]:
    reasons: list[str] = []

    if discount_pct is not None and discount_pct >= UNDERVALUED_DISCOUNT_MIN:
        reasons.append(f"sleva {discount_pct:.0f}% >= {UNDERVALUED_DISCOUNT_MIN:.0f}%")

    if pe is not None and pb is not None and pe <= UNDERVALUED_PE_MAX and pb <= UNDERVALUED_PB_MAX:
        reasons.append(
            f"P/E {pe:.1f} <= {UNDERVALUED_PE_MAX:.0f} a P/B {pb:.2f} <= {UNDERVALUED_PB_MAX:.1f}"
        )

    return (len(reasons) > 0, "; ".join(reasons))


def _compute_score(
    is_macro: bool,
    fresh: bool,
    rr: float | None,
    undervalued: bool,
) -> int:
    if not fresh or is_macro:
        return 30
    score = 60
    if rr is not None and rr >= TARGET_RR:
        score += 20
    if undervalued:
        score += 20
    return min(score, 100)


def build_signal(row: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    symbol = str(row.get("Aktivum") or row.get("symbol") or "UNKNOWN").strip()
    regime = str(row.get("Kos") or row.get("status") or row.get("regime") or "").strip().upper()
    is_macro = regime == "MACRO_FILTER"
    fresh = _to_bool(row.get("Cerstva_data") if "Cerstva_data" in row else row.get("fresh"))

    price = _to_float(row.get("Cena") or row.get("price"))
    dist_sl_pct = _to_float(row.get("Dist_SL_pct"))
    dist_tp_pct = _to_float(row.get("Dist_TP_pct"))
    rsi14 = _to_float(row.get("RSI14") or row.get("rsi14"))
    pe = _to_float(row.get("PE") or row.get("pe"))
    pb = _to_float(row.get("PB") or row.get("pb"))
    discount = _to_float(row.get("Sleva_pct") or row.get("discount_pct"))

    undervalued, value_reason = evaluate_undervalued(discount, pe, pb)

    entry_zone = "—"
    entry_timing = "Vynechat (nečerstvá data nebo makro filtr)"
    side = "WAIT"
    action = "FILTR / NEOBCHODOVAT"
    quality = "FILTR"
    stop_loss: float | None = None
    take_profit: float | None = None
    sl_long: float | None = None
    sl_short: float | None = None
    rr: float | None = None
    opportunity = False

    if fresh and not is_macro:
        opportunity = True
        is_short = "BEAR" in regime or "SHORT" in regime
        side = "SHORT" if is_short else "LONG"
        action = f"VSTUP {side}"
        quality = "KVALITNÍ SETUP"

        if price is not None:
            low = _round_price(symbol, price * 0.996)
            high = _round_price(symbol, price * 1.004)
            entry_zone = f"{low} – {high}"
            entry_timing = f"Dnes / nejbližší seance v pásmu {low}–{high}"

        raw_sl_long = _to_float(row.get("SL_long"))
        raw_sl_short = _to_float(row.get("SL_short"))

        if is_short:
            stop_loss = raw_sl_short if raw_sl_short is not None else (
                price * (1 + dist_sl_pct / 100.0) if price and dist_sl_pct else None
            )
            take_profit = raw_sl_long if raw_sl_long is not None else (
                price * (1 - dist_tp_pct / 100.0) if price and dist_tp_pct else None
            )
            if price is not None and stop_loss is not None and take_profit is not None and (stop_loss - price) > 0:
                rr = round((price - take_profit) / (stop_loss - price), 2)
        else:
            stop_loss = raw_sl_long if raw_sl_long is not None else (
                price * (1 - dist_sl_pct / 100.0) if price and dist_sl_pct else None
            )
            take_profit = raw_sl_short if raw_sl_short is not None else (
                price * (1 + dist_tp_pct / 100.0) if price and dist_tp_pct else None
            )
            if price is not None and stop_loss is not None and take_profit is not None and (price - stop_loss) > 0:
                rr = round((take_profit - price) / (price - stop_loss), 2)

        if rr is None and dist_sl_pct and dist_tp_pct and dist_sl_pct > 0:
            rr = round(max(dist_tp_pct / dist_sl_pct, TARGET_RR), 2)

        stop_loss = _round_price(symbol, stop_loss)
        take_profit = _round_price(symbol, take_profit)
        sl_long = _round_price(symbol, raw_sl_long)
        sl_short = _round_price(symbol, raw_sl_short)
    elif not fresh:
        entry_timing = "Vynechat (nečerstvá data)"
    else:
        entry_timing = "Vynechat (makro filtr)"

    score = _compute_score(is_macro, fresh, rr, undervalued)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    date_str = str(row.get("Datum_baru") or row.get("date") or now_iso[:10])

    reason_parts = [
        "čerstvá data" if fresh else "nečerstvá data",
        f"režim {regime}" if regime else "režim —",
    ]
    if rsi14 is not None:
        reason_parts.append(f"RSI14 {rsi14:.1f}")
    if pe is not None and pb is not None:
        reason_parts.append(f"P/E {pe:.1f}, P/B {pb:.2f}")
    if discount is not None:
        reason_parts.append(f"diskont {discount:.1f}%")
    if rr is not None:
        reason_parts.append(f"R:R {rr:.2f}")
    if undervalued and value_reason:
        reason_parts.append(f"VALUE ({value_reason})")

    signal = {
        "symbol": symbol,
        "date": date_str,
        "time_utc": now_iso,
        "source_file": str(row.get("_source_file") or ""),
        "side": side,
        "action": action,
        "quality": quality,
        "score": score,
        "opportunity": opportunity,
        "undervalued": undervalued,
        "value_reason": value_reason,
        "fresh": fresh,
        "price": _round_price(symbol, price),
        "entry_zone": entry_zone,
        "entry_timing": entry_timing,
        "stop_loss": stop_loss if stop_loss is not None else "",
        "take_profit": take_profit if take_profit is not None else "",
        "rr": rr if rr is not None else "",
        "pe": round(pe, 2) if pe is not None else "",
        "pb": round(pb, 2) if pb is not None else "",
        "discount_pct": round(discount, 1) if discount is not None else "",
        "status": regime,
        "max_r": "",
        "reason": ", ".join(reason_parts),
    }

    row_obj = {
        "symbol": symbol,
        "date": date_str,
        "price": _round_price(symbol, price),
        "sl_long": sl_long if sl_long is not None else "",
        "sl_short": sl_short if sl_short is not None else "",
        "status": regime,
        "fresh": fresh,
        "max_r": "",
        "opportunity": opportunity,
        "undervalued": undervalued,
        "value_reason": value_reason,
        "action": action,
        "quality": quality,
        "score": score,
        "entry_zone": entry_zone,
        "entry_timing": entry_timing,
        "stop_loss": stop_loss if stop_loss is not None else "",
        "take_profit": take_profit if take_profit is not None else "",
        "rr": rr if rr is not None else "",
        "pe": round(pe, 2) if pe is not None else "",
        "pb": round(pb, 2) if pb is not None else "",
        "discount_pct": round(discount, 1) if discount is not None else "",
        "reason": signal["reason"],
    }
    return signal, row_obj


def main() -> None:
    snaps = sorted([p for p in LOGS_DIR.glob("trade_orders_*.csv") if p.stat().st_size > 0])
    if not snaps:
        raise FileNotFoundError("V data_logs/ nebyl nalezen žádný trade_orders_*.csv snapshot.")

    latest_snap = snaps[-1]
    df = pd.read_csv(latest_snap, sep=None, engine="python")
    df = df.astype(object).where(pd.notna(df), "")

    signals: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for _, r in df.iterrows():
        row_dict = r.to_dict()
        row_dict["_source_file"] = latest_snap.name
        sig, row_obj = build_signal(row_dict)
        signals.append(sig)
        rows.append(row_obj)

    opportunities_count = sum(1 for s in signals if bool(s.get("opportunity")))
    undervalued_count = sum(1 for s in signals if bool(s.get("undervalued")))

    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_file": latest_snap.name,
        "opportunities_count": opportunities_count,
        "undervalued_count": undervalued_count,
        "undervalued_rule": {
            "discount_pct_min": UNDERVALUED_DISCOUNT_MIN,
            "pe_max": UNDERVALUED_PE_MAX,
            "pb_max": UNDERVALUED_PB_MAX,
        },
        "signals": signals,
        "rows": rows,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"Vygenerováno {OUT_JSON} z {latest_snap.name}: "
        f"{opportunities_count} aktivních, {undervalued_count} podhodnocených."
    )


if __name__ == "__main__":
    main()
