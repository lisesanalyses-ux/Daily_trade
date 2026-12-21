from datetime import datetime, timezone
import json
from pathlib import Path
import re
import pandas as pd

MIN_RR_FOR_OPPORTUNITY = 1.5


def _read_table(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, sep=None, engine="python")


def _to_float(val) -> float | None:
    if val is None:
        return None
    s = str(val).strip().replace("\u00a0", "").replace(" ", "")
    if not s or s.lower() in ("nan", "none", "null", "-", "—", ""):
        return None
    s = s.replace("%", "")
    if "," in s and "." in s:
        s = s.replace(",", "")
    else:
        s = s.replace(",", ".")
    m = re.search(r"[-+]?\d*\.?\d+", s)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def _pick_val(row: pd.Series, candidates: list[str], default: str = "") -> str:
    for col in candidates:
        if col in row.index:
            val = str(row[col]).strip()
            if val and val.lower() not in ("nan", "none"):
                return val
    return default


def _is_fresh(val: str) -> bool:
    v = val.strip().lower()
    if v in ("true", "1", "yes", "ano", "ok", "fresh"):
        return True
    num = _to_float(v)
    return num is not None and num <= 2


def _decimals_for_price(price: float | None) -> int:
    if price is None:
        return 2
    abs_p = abs(price)
    if abs_p < 10:
        return 4
    if abs_p < 100:
        return 3
    return 2


def _fmt_price(val: float | None, ref_price: float | None = None) -> str:
    if val is None:
        return "—"
    dec = _decimals_for_price(ref_price if ref_price is not None else val)
    return f"{val:.{dec}f}"


def _calc_rr(
    side: str,
    entry_ref: float | None,
    sl_val: float | None,
    tp_val: float | None,
) -> float | None:
    if entry_ref is None or sl_val is None or tp_val is None:
        return None
    if side == "LONG":
        risk = entry_ref - sl_val
        reward = tp_val - entry_ref
    elif side == "SHORT":
        risk = sl_val - entry_ref
        reward = entry_ref - tp_val
    else:
        return None

    if risk <= 0 or reward <= 0:
        return None
    return round(reward / risk, 2)


def _build_signal(row: pd.Series, now_iso: str, source_name: str) -> dict:
    symbol = _pick_val(row, ["Aktivum", "Symbol", "Pair", "Ticker"], "UNKNOWN")
    date_val = _pick_val(row, ["Datum_dat", "Datum", "Date", "Timestamp"], now_iso[:10])
    regime = _pick_val(row, ["Kos", "Regime", "Status", "Signal"], "NEUTRAL")
    fresh_raw = _pick_val(row, ["Cerstva_data", "Fresh", "Stari_dni"], "")
    fresh = _is_fresh(fresh_raw)

    price = _to_float(_pick_val(row, ["Cena", "Price", "Close", "Last"]))
    sl_long = _to_float(_pick_val(row, ["SL_long", "SL_Long", "SL", "Stop_Loss"]))
    sl_short = _to_float(_pick_val(row, ["SL_short", "SL_Short", "TP", "Target"]))
    dist_sl = _to_float(_pick_val(row, ["Dist_SL_pct", "SL_pct", "Stop_pct"]))
    dist_tp = _to_float(_pick_val(row, ["Dist_TP_pct", "TP_pct"]))
    max_r = _to_float(_pick_val(row, ["Max_ztrata_R", "R_multiple", "Score"]))
    rsi = _to_float(_pick_val(row, ["RSI14", "RSI"]))

    pe = _to_float(_pick_val(row, ["PE", "P_E", "PERatio"]))
    pb = _to_float(_pick_val(row, ["PB", "P_B", "PBRatio"]))
    discount_pct = _to_float(_pick_val(row, ["Sleva_pct", "Discount_pct", "Upside_pct"]))

    reg_up = regime.upper()
    if "SHORT" in reg_up or "BEAR" in reg_up:
        side = "SHORT"
    elif "LONG" in reg_up or "BULL" in reg_up or "RECLAIM" in reg_up:
        side = "LONG"
    elif price is not None and sl_long is not None and sl_short is not None:
        side = "LONG" if sl_long < price < sl_short else "SHORT"
    else:
        side = "WAIT"

    undervalued_reasons = []
    if pe is not None and 0 < pe <= 15:
        undervalued_reasons.append(f"P/E {pe:.1f}")
    if pb is not None and 0 < pb <= 1.5:
        undervalued_reasons.append(f"P/B {pb:.2f}")
    if discount_pct is not None and discount_pct >= 15:
        undervalued_reasons.append(f"diskont {discount_pct:.1f}%")
    if price is not None and sl_short is not None and price > 0 and side == "LONG":
        upside = ((sl_short - price) / price) * 100
        if upside >= 15:
            undervalued_reasons.append(f"potenciál k TP +{upside:.1f}%")
    is_undervalued = len(undervalued_reasons) > 0

    entry_low = entry_high = sl_val = tp_val = rr = None
    entry_timing = "ČEKAT NA POTVRZENÍ"

    if price is not None and price > 0:
        if side == "LONG":
            entry_low = price * 0.995
            entry_high = price * 1.003
            entry_mid = (entry_low + entry_high) / 2.0

            sl_val = sl_long if sl_long is not None else price * (1 - abs(dist_sl or 2.0) / 100)
            tp_val = sl_short if sl_short is not None else price * (1 + abs(dist_tp or 4.0) / 100)

            rr = _calc_rr("LONG", entry_mid, sl_val, tp_val)
            if rr is None and dist_tp is not None and abs(dist_sl or 0) > 0:
                rr = round(abs(dist_tp) / abs(dist_sl), 2)
        elif side == "SHORT":
            entry_low = price * 0.997
            entry_high = price * 1.005
            entry_mid = (entry_low + entry_high) / 2.0

            sl_val = sl_short if sl_short is not None else price * (1 + abs(dist_sl or 2.0) / 100)
            tp_val = sl_long if sl_long is not None else price * (1 - abs(dist_tp or 4.0) / 100)

            rr = _calc_rr("SHORT", entry_mid, sl_val, tp_val)
            if rr is None and dist_tp is not None and abs(dist_sl or 0) > 0:
                rr = round(abs(dist_tp) / abs(dist_sl), 2)

    score = 0
    if fresh:
        score += 30
    if "MACRO_FILTER" not in reg_up and regime:
        score += 20
    if side in ("LONG", "SHORT"):
        score += 15
    if is_undervalued:
        score += 20
    if rr is not None and rr >= MIN_RR_FOR_OPPORTUNITY:
        score += 15
    elif rr is not None and rr >= 1.0:
        score += 8

    has_good_rr = rr is not None and rr >= MIN_RR_FOR_OPPORTUNITY
    opportunity = bool(fresh and score >= 65 and has_good_rr)

    low_str = _fmt_price(entry_low, price)
    high_str = _fmt_price(entry_high, price)

    if opportunity:
        quality = "KVALITNÍ SETUP"
        action = f"VSTUP {side}"
        entry_timing = (
            f"Dnes / nejbližší seance v pásmu {low_str}–{high_str}"
            if entry_low is not None
            else "Dnes po openu"
        )
    elif fresh and score >= 65 and side in ("LONG", "SHORT"):
        quality = "SLABŠÍ R:R"
        action = f"SLEDOVAT ({side})"
        entry_timing = (
            f"Čekat na lepší R:R (>= {MIN_RR_FOR_OPPORTUNITY:.1f}) blízko {low_str}"
            if entry_low is not None
            else "Čekat na lepší R:R"
        )
    elif score >= 40:
        quality = "SLEDOVAT"
        action = f"SLEDOVAT ({side})"
        entry_timing = (
            f"Limitní pullback blízko {low_str}"
            if entry_low is not None
            else "Čekat na uzavření svíčky"
        )
    else:
        quality = "FILTR"
        action = "FILTR / NEOBCHODOVAT"
        entry_timing = "Vynechat (nečerstvá data nebo makro filtr)"

    reasons = ["čerstvá data" if fresh else "starší/nejistá data"]
    if regime:
        reasons.append(f"režim {regime}")
    if rsi is not None:
        reasons.append(f"RSI14 {rsi:.1f}")
    reasons.extend(undervalued_reasons)
    if rr is not None:
        reasons.append(f"R:R {rr:.2f}")
    if fresh and score >= 65 and not has_good_rr:
        reasons.append(f"pod limitem R:R {MIN_RR_FOR_OPPORTUNITY:.1f}")

    dec = _decimals_for_price(price)
    entry_zone = (
        f"{entry_low:.{dec}f} – {entry_high:.{dec}f}"
        if entry_low is not None and entry_high is not None
        else "—"
    )

    return {
        "symbol": symbol,
        "date": date_val,
        "time_utc": now_iso,
        "source_file": source_name,
        "side": side,
        "action": action,
        "quality": quality,
        "score": score,
        "opportunity": opportunity,
        "undervalued": is_undervalued,
        "fresh": fresh,
        "price": round(price, dec) if price is not None else "",
        "entry_zone": entry_zone,
        "entry_timing": entry_timing,
        "stop_loss": round(sl_val, dec) if sl_val is not None else "",
        "take_profit": round(tp_val, dec) if tp_val is not None else "",
        "rr": rr if rr is not None else "",
        "pe": pe if pe is not None else "",
        "pb": pb if pb is not None else "",
        "discount_pct": discount_pct if discount_pct is not None else "",
        "status": regime,
        "max_r": max_r if max_r is not None else "",
        "reason": ", ".join(reasons),
    }


def evaluate_sl_tp(
    logs_dir: Path = Path("data_logs"),
    out_csv: Path | None = None,
    out_json: Path = Path("docs/data.json"),
) -> Path:
    snapshots = sorted(
        [p for p in logs_dir.glob("trade_orders_*.csv") if p.stat().st_size > 0]
    )
    if not snapshots:
        raise FileNotFoundError(f"Nenalezeny žádné neprázdné trade_orders_*.csv v {logs_dir}")

    latest = snapshots[-1]
    df = _read_table(latest).fillna("")
    if df.empty:
        raise ValueError(f"Soubor {latest} neobsahuje žádné datové řádky.")

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    signals = [_build_signal(r, now_iso, latest.name) for _, r in df.tail(50).iterrows()]
    signals.sort(key=lambda s: (s["opportunity"], s["score"]), reverse=True)

    eval_path = out_csv if out_csv is not None else (logs_dir / "sl_tp_eval.csv")
    eval_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(signals).to_csv(eval_path, index=False)

    rows = [
        {
            "symbol": s["symbol"],
            "date": s["date"],
            "price": s["price"],
            "sl_long": s["stop_loss"] if s["side"] == "LONG" else s["take_profit"],
            "sl_short": s["take_profit"] if s["side"] == "LONG" else s["stop_loss"],
            "status": s["status"],
            "fresh": s["fresh"],
            "max_r": s["max_r"],
            "opportunity": s["opportunity"],
            "undervalued": s["undervalued"],
            "action": s["action"],
            "quality": s["quality"],
            "score": s["score"],
            "entry_zone": s["entry_zone"],
            "entry_timing": s["entry_timing"],
            "stop_loss": s["stop_loss"],
            "take_profit": s["take_profit"],
            "rr": s["rr"],
            "pe": s["pe"],
            "pb": s["pb"],
            "discount_pct": s["discount_pct"],
            "reason": s["reason"],
        }
        for s in signals
    ]

    payload = {
        "updated_at": now_iso,
        "source_file": latest.name,
        "opportunities_count": sum(1 for s in signals if s["opportunity"]),
        "undervalued_count": sum(1 for s in signals if s["undervalued"]),
        "signals": signals,
        "rows": rows,
    }

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    print(f"Uloženo: {eval_path} a {out_json} (signálů: {len(signals)})")
    return eval_path


if __name__ == "__main__":
    evaluate_sl_tp(Path("data_logs"))
