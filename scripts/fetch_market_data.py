from datetime import datetime, timezone
import json
from pathlib import Path
import urllib.parse
import urllib.request
import pandas as pd

TARGET_RR = 1.5
MAX_STALE_DAYS_CRYPTO = 2
MAX_STALE_DAYS_MARKET = 3

ASSETS = [
    {
        "symbol": "Bitcoin",
        "stooq": None,
        "yahoo": None,
        "frankfurter": False,
        "coingecko": "bitcoin",
        "regime": "HIGH_VOL_TACTICAL",
        "pe": "",
        "pb": "",
        "discount": 22.0,
        "sl_pct": 7.5,
        "tp_pct": 11.25,
    },
    {
        "symbol": "Crude Oil",
        "stooq": "cl.f",
        "yahoo": "CL=F",
        "frankfurter": False,
        "coingecko": None,
        "regime": "BEAR_TREND",
        "pe": 11.5,
        "pb": 1.40,
        "discount": 16.0,
        "sl_pct": 5.2,
        "tp_pct": 7.8,
    },
    {
        "symbol": "S&P 500",
        "stooq": "^spx",
        "yahoo": "^GSPC",
        "frankfurter": False,
        "coingecko": None,
        "regime": "WATCH_RECLAIM",
        "pe": 21.0,
        "pb": 4.20,
        "discount": 5.0,
        "sl_pct": 2.2,
        "tp_pct": 3.3,
    },
    {
        "symbol": "Gold",
        "stooq": "gc.f",
        "yahoo": "GC=F",
        "frankfurter": False,
        "coingecko": None,
        "regime": "BEAR_TREND",
        "pe": "",
        "pb": "",
        "discount": 8.0,
        "sl_pct": 4.3,
        "tp_pct": 6.45,
    },
    {
        "symbol": "EUR/USD",
        "stooq": "eurusd",
        "yahoo": "EURUSD=X",
        "frankfurter": True,
        "coingecko": None,
        "regime": "BEAR_TREND",
        "pe": "",
        "pb": "",
        "discount": "",
        "sl_pct": 1.0,
        "tp_pct": 1.5,
    },
    {
        "symbol": "DXY",
        "stooq": "dx.f",
        "yahoo": "DX-Y.NYB",
        "frankfurter": False,
        "coingecko": None,
        "regime": "MACRO_FILTER",
        "pe": "",
        "pb": "",
        "discount": "",
        "sl_pct": "",
        "tp_pct": "",
    },
    {
        "symbol": "VIX",
        "stooq": "^vix",
        "yahoo": "^VIX",
        "frankfurter": False,
        "coingecko": None,
        "regime": "MACRO_FILTER",
        "pe": "",
        "pb": "",
        "discount": "",
        "sl_pct": "",
        "tp_pct": "",
    },
]

FetchResult = tuple[
    float | None,
    float | None,
    bool,
    str,
    str | None,
    dict[str, float] | None,
]


def _http_get_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
            "Accept": "application/json,text/csv,*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _rsi14(closes: pd.Series) -> float | None:
    if len(closes) < 15:
        return None
    delta = closes.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, pd.NA)
    rsi = 100 - (100 / (1 + rs))
    val = rsi.iloc[-1]
    return round(float(val), 1) if pd.notna(val) else None


def _parse_bar_date(raw_date: str) -> datetime | None:
    s = raw_date.strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _safe_float(val: object) -> float | None:
    if val in (None, "", "—"):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _fetch_stooq(ticker: str, now_utc: datetime) -> FetchResult:
    url = f"https://stooq.com/q/d/l/?s={ticker}&i=d"
    txt = _http_get_text(url)
    lines = [ln for ln in txt.splitlines() if ln and not ln.startswith("Date,")]
    if not lines:
        snippet = " ".join(txt.strip().split())[:120]
        return None, None, False, f"prázdná odpověď Stooq ({snippet})", None, None

    parsed: list[tuple[datetime | None, dict[str, float]]] = []
    for ln in lines[-90:]:
        parts = ln.split(",")
        if len(parts) >= 5:
            close_val = _safe_float(parts[4])
            if close_val is None:
                continue
            open_val = _safe_float(parts[1]) if len(parts) > 1 else close_val
            high_val = _safe_float(parts[2]) if len(parts) > 2 else close_val
            low_val = _safe_float(parts[3]) if len(parts) > 3 else close_val
            dt = _parse_bar_date(parts[0])
            parsed.append(
                (
                    dt,
                    {
                        "open": open_val if open_val is not None else close_val,
                        "high": high_val if high_val is not None else close_val,
                        "low": low_val if low_val is not None else close_val,
                        "close": close_val,
                    },
                )
            )

    if not parsed:
        snippet = " ".join(lines[0].strip().split())[:120]
        return None, None, False, f"chybí platné zavírací ceny ({snippet})", None, None

    closes = pd.Series([p[1]["close"] for p in parsed], dtype="float64")
    last_dt, last_ohlc = parsed[-1]
    last_price = last_ohlc["close"]
    rsi = _rsi14(closes)
    bar_date = last_dt.date().isoformat() if last_dt else None

    if last_dt is None:
        return last_price, rsi, False, "neznámé datum posledního baru", None, last_ohlc

    age_days = (now_utc.date() - last_dt.date()).days
    if age_days < 0:
        return last_price, rsi, False, "datum baru v budoucnu", bar_date, last_ohlc
    if age_days > MAX_STALE_DAYS_MARKET:
        return last_price, rsi, False, f"bar starý {age_days} dní ({bar_date})", bar_date, last_ohlc

    return last_price, rsi, True, f"stooq bar {bar_date}", bar_date, last_ohlc


def _fetch_yahoo_chart(ticker: str, now_utc: datetime) -> FetchResult:
    encoded = urllib.parse.quote(ticker, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=3mo&interval=1d"
    payload = json.loads(_http_get_text(url))
    result = ((payload.get("chart") or {}).get("result") or [None])[0]
    if not result:
        return None, None, False, "prázdná odpověď Yahoo", None, None

    timestamps = result.get("timestamp") or []
    quote = (((result.get("indicators") or {}).get("quote")) or [{}])[0]
    opens_raw = quote.get("open") or []
    highs_raw = quote.get("high") or []
    lows_raw = quote.get("low") or []
    closes_raw = quote.get("close") or []

    pairs: list[tuple[int, dict[str, float]]] = []
    for i, (ts, c) in enumerate(zip(timestamps, closes_raw)):
        close_val = _safe_float(c)
        if ts is None or close_val is None:
            continue
        open_val = _safe_float(opens_raw[i]) if i < len(opens_raw) else close_val
        high_val = _safe_float(highs_raw[i]) if i < len(highs_raw) else close_val
        low_val = _safe_float(lows_raw[i]) if i < len(lows_raw) else close_val
        pairs.append(
            (
                int(ts),
                {
                    "open": open_val if open_val is not None else close_val,
                    "high": high_val if high_val is not None else close_val,
                    "low": low_val if low_val is not None else close_val,
                    "close": close_val,
                },
            )
        )

    if not pairs:
        return None, None, False, "chybí zavírací ceny Yahoo", None, None

    closes = pd.Series([p[1]["close"] for p in pairs], dtype="float64")
    last_dt = datetime.fromtimestamp(pairs[-1][0], tz=timezone.utc)
    last_ohlc = pairs[-1][1]
    last_price = last_ohlc["close"]
    rsi = _rsi14(closes)
    bar_date = last_dt.date().isoformat()
    age_days = (now_utc.date() - last_dt.date()).days

    if age_days < 0:
        return last_price, rsi, False, "datum Yahoo v budoucnu", bar_date, last_ohlc
    if age_days > MAX_STALE_DAYS_MARKET:
        return last_price, rsi, False, f"yahoo bar starý {age_days} dní ({bar_date})", bar_date, last_ohlc

    return last_price, rsi, True, f"yahoo bar {bar_date}", bar_date, last_ohlc


def _fetch_frankfurter_eurusd(now_utc: datetime) -> FetchResult:
    url = "https://api.frankfurter.app/latest?from=EUR&to=USD"
    data = json.loads(_http_get_text(url))
    rate = (data.get("rates") or {}).get("USD")
    date_raw = data.get("date")
    if rate is None or not date_raw:
        return None, None, False, "neplatná odpověď Frankfurter", None, None

    last_dt = _parse_bar_date(str(date_raw))
    price = float(rate)
    ohlc = {"open": price, "high": price, "low": price, "close": price}
    if last_dt is None:
        return price, None, False, "neznámé datum Frankfurter", None, ohlc

    bar_date = last_dt.date().isoformat()
    age_days = (now_utc.date() - last_dt.date()).days
    if age_days > MAX_STALE_DAYS_MARKET:
        return price, None, False, f"frankfurter starý {age_days} dní ({bar_date})", bar_date, ohlc

    return price, None, True, f"frankfurter {bar_date}", bar_date, ohlc


def _fetch_coingecko(coin_id: str, now_utc: datetime) -> FetchResult:
    url = f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart?vs_currency=usd&days=30&interval=daily"
    data = json.loads(_http_get_text(url))
    prices_raw = data.get("prices", [])
    valid = [p for p in prices_raw if isinstance(p, list) and len(p) == 2]
    if not valid:
        return None, None, False, "prázdná odpověď CoinGecko", None, None

    closes = pd.Series([float(p[1]) for p in valid], dtype="float64")
    last_ts_ms = float(valid[-1][0])
    last_dt = datetime.fromtimestamp(last_ts_ms / 1000.0, tz=timezone.utc)
    price = float(closes.iloc[-1])
    ohlc = {"open": price, "high": price, "low": price, "close": price}
    rsi = _rsi14(closes)
    bar_date = last_dt.date().isoformat()

    age_days = (now_utc - last_dt).total_seconds() / 86400.0
    if age_days > MAX_STALE_DAYS_CRYPTO:
        return price, rsi, False, f"data stará {age_days:.1f} dne", bar_date, ohlc

    return price, rsi, True, f"coingecko utc {bar_date}", bar_date, ohlc


def _load_fallback_map(logs_dir: Path) -> dict[str, dict]:
    snaps = sorted([p for p in logs_dir.glob("trade_orders_*.csv") if p.stat().st_size > 0])
    if not snaps:
        return {}
    df = pd.read_csv(snaps[-1], sep=None, engine="python")
    df = df.astype(object).where(pd.notna(df), "")
    out = {}
    for _, r in df.iterrows():
        sym = str(r.get("Aktivum", "")).strip()
        if sym:
            out[sym] = r.to_dict()
    return out


def _effective_tp_pct(cfg: dict) -> float:
    sl_pct = float(cfg["sl_pct"] or 3.0)
    min_tp_pct = sl_pct * TARGET_RR
    raw_tp = cfg.get("tp_pct")
    if raw_tp in ("", None):
        return round(min_tp_pct, 4)
    tp_pct = float(raw_tp)
    return round(max(tp_pct, min_tp_pct), 4)


def _save_ohlc_snapshot(logs_dir: Path, day_tag: str, rows: list[dict]) -> Path:
    out_file = logs_dir / f"ohlc_{day_tag}.csv"
    df = pd.DataFrame(rows)
    cols = ["symbol", "date", "open", "high", "low", "close", "source_type"]
    df = df[[c for c in cols if c in df.columns]]
    df.to_csv(out_file, index=False)
    return out_file


def fetch_market_data(logs_dir: Path = Path("data_logs")) -> Path:
    logs_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    day_tag = now.strftime("%Y%m%d")
    date_str = now.strftime("%Y-%m-%d")
    out_file = logs_dir / f"trade_orders_{day_tag}.csv"

    fallback = _load_fallback_map(logs_dir)
    records = []
    ohlc_rows = []

    for cfg in ASSETS:
        sym = cfg["symbol"]
        price = None
        rsi = None
        is_fresh = False
        bar_date = None
        ohlc = None
        notes: list[str] = []

        if cfg.get("coingecko"):
            try:
                price, rsi, is_fresh, note, bar_date, ohlc = _fetch_coingecko(cfg["coingecko"], now)
                notes.append(note)
            except Exception as exc:
                notes.append(f"coingecko chyba: {exc}")
        else:
            if cfg.get("stooq"):
                try:
                    p, r, ok, note, bd, o = _fetch_stooq(cfg["stooq"], now)
                    notes.append(note)
                    if p is not None:
                        price, rsi, is_fresh, bar_date, ohlc = p, r, ok, bd, o
                except Exception as exc:
                    notes.append(f"stooq chyba: {exc}")

            if not is_fresh and cfg.get("yahoo"):
                try:
                    p, r, ok, note, bd, o = _fetch_yahoo_chart(cfg["yahoo"], now)
                    notes.append(note)
                    if p is not None and (ok or price is None):
                        price = p
                        if r is not None:
                            rsi = r
                        is_fresh = ok
                        bar_date = bd or bar_date
                        ohlc = o or ohlc
                except Exception as exc:
                    notes.append(f"yahoo chyba: {exc}")

            if not is_fresh and cfg.get("frankfurter"):
                try:
                    p, r, ok, note, bd, o = _fetch_frankfurter_eurusd(now)
                    notes.append(note)
                    if p is not None and (ok or price is None):
                        price = p
                        if r is not None:
                            rsi = r
                        is_fresh = ok
                        bar_date = bd or bar_date
                        ohlc = o or ohlc
                except Exception as exc:
                    notes.append(f"frankfurter chyba: {exc}")

        note_joined = " | ".join(notes) if notes else "není nakonfigurován zdroj"

        prev = fallback.get(sym, {})
        used_fallback = False
        if price is None and prev.get("Cena") not in ("", None):
            try:
                price = float(str(prev["Cena"]).replace(",", "."))
                used_fallback = True
                is_fresh = False
            except ValueError:
                price = None

        if rsi is None and prev.get("RSI14") not in ("", None):
            try:
                rsi = float(str(prev["RSI14"]).replace(",", "."))
            except ValueError:
                rsi = None

        regime = cfg["regime"]
        sl_pct = float(cfg["sl_pct"] or 3.0) if cfg["sl_pct"] not in ("", None) else 3.0
        tp_pct = _effective_tp_pct(cfg) if regime != "MACRO_FILTER" else ""

        sl_long = sl_short = ""
        if price is not None and regime != "MACRO_FILTER":
            sl_frac = sl_pct / 100.0
            tp_frac = float(tp_pct) / 100.0
            if "BEAR" in regime or "SHORT" in regime:
                sl_short = round(price * (1 + sl_frac), 5)
                sl_long = round(price * (1 - tp_frac), 5)
            else:
                sl_long = round(price * (1 - sl_frac), 5)
                sl_short = round(price * (1 + tp_frac), 5)

        fresh_flag = "true" if (is_fresh and not used_fallback and price is not None) else "false"
        if used_fallback:
            print(f"::warning::{sym}: použit fallback z předchozího snapshotu ({note_joined})")
        elif fresh_flag == "false":
            print(f"::warning::{sym}: označeno jako nečerstvé ({note_joined})")

        records.append({
            "Aktivum": sym,
            "Datum_dat": date_str,
            "Datum_baru": bar_date or "",
            "Kos": regime,
            "Cerstva_data": fresh_flag,
            "Cena": round(price, 5) if price is not None else "",
            "SL_long": sl_long,
            "SL_short": sl_short,
            "Dist_SL_pct": cfg["sl_pct"],
            "Dist_TP_pct": tp_pct,
            "RSI14": rsi if rsi is not None else "",
            "PE": cfg["pe"],
            "PB": cfg["pb"],
            "Sleva_pct": cfg["discount"],
        })

        if price is not None:
            has_real_ohlc = (
                ohlc is not None
                and not used_fallback
                and not (ohlc["high"] == ohlc["low"] == ohlc["close"])
            )
            ohlc_rows.append({
                "symbol": sym,
                "date": bar_date or date_str,
                "open": round(ohlc["open"], 5) if ohlc else round(price, 5),
                "high": round(ohlc["high"], 5) if ohlc else round(price, 5),
                "low": round(ohlc["low"], 5) if ohlc else round(price, 5),
                "close": round(price, 5),
                "source_type": "OHLC" if has_real_ohlc else "CLOSE_ONLY",
            })

    pd.DataFrame(records).to_csv(out_file, index=False)
    ohlc_file = _save_ohlc_snapshot(logs_dir, day_tag, ohlc_rows)
    print(f"Zapsáno {len(records)} položek do {out_file} a {len(ohlc_rows)} řádků do {ohlc_file}")
    return out_file


if __name__ == "__main__":
    fetch_market_data(Path("data_logs"))
