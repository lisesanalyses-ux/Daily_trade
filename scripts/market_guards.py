from __future__ import annotations

from datetime import date, datetime
from typing import Any

# Pevné svátky (MM-DD) + typické prodloužené okno kolem Vánoc
FIXED_HOLIDAYS_MMDD: set[str] = {
    "01-01",
    "12-25",
    "12-26",
}

# Výchozí prahy (lze upravit podle instrumentu)
DEFAULT_MAX_BASIS_PCT: dict[str, float] = {
    "Gold": 0.5,
    "Crude Oil": 0.8,
    "Bitcoin": 1.0,
    "S&P 500": 0.5,
    "EUR/USD": 0.3,
}


def _parse_date(raw: Any) -> date | None:
    if not raw:
        return None
    s = str(raw).strip()[:10]
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def check_holiday_window(snapshot_date: Any, bar_date: Any = None) -> tuple[bool, str]:
    d = _parse_date(bar_date) or _parse_date(snapshot_date)
    if d is None:
        return False, ""

    mmdd = d.strftime("%m-%d")
    if d.weekday() >= 5:
        return True, "víkendová seance (nízká likvidita)"
    if mmdd in FIXED_HOLIDAYS_MMDD:
        return True, f"sváteční den ({mmdd})"
    if d.month == 12 and d.day in (24, 31):
        return True, f"zkrácená sváteční seance ({mmdd})"
    return False, ""


def check_basis_and_gap(
    symbol: str,
    price: float | None,
    ref_price: float | None,
    entry_low: float | None,
    entry_high: float | None,
    holiday_risk: bool,
) -> dict[str, Any]:
    basis_pct: float | None = None
    basis_warning = False
    gap_blocked = False
    notes: list[str] = []

    if price is not None and ref_price is not None and ref_price > 0:
        basis_pct = round(abs(price - ref_price) / ref_price * 100.0, 3)
        limit_pct = DEFAULT_MAX_BASIS_PCT.get(symbol, 0.75)
        if basis_pct > limit_pct:
            basis_warning = True
            notes.append(f"spread spot/ref {basis_pct:.2f}% > {limit_pct:.2f}%")

    if price is not None and entry_low is not None and entry_high is not None and entry_high > entry_low:
        band = entry_high - entry_low
        if price < entry_low - 0.5 * band or price > entry_high + 0.5 * band:
            gap_blocked = True
            notes.append("cena mimo entry_zone (>0.5x šířky pásma)")

    if holiday_risk:
        notes.append("sváteční/víkendový režim – nebrat gap marketem")

    return {
        "basis_spread_pct": basis_pct if basis_pct is not None else "",
        "basis_warning": basis_warning,
        "gap_blocked": gap_blocked,
        "guard_note": "; ".join(notes),
    }
