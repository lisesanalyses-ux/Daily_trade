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


def _fetch_stooq(ticker: str, now_utc: datetime) -> tuple[float | None, float | None, bool, str]:
    url = f"https://stooq.com/q/d/l/?s={ticker}&i=d"
    txt = _http_get_text(url)
    lines = [ln for ln in txt.splitlines() if ln and not ln.startswith("Date,")]
    if not lines:
        snippet = " ".join(txt.strip().split())[:120]
        return None, None, False, f"prázdná odpověď Stooq ({snippet})"

    parsed: list[tuple[datetime | None, float]] = []
    for ln in lines[-90:]:
        parts = ln.split(",")
        if len(parts) >= 5:
            try:
                close_val = float(parts[4])
            except ValueError:
                continue
            dt = _parse_bar_date(parts[0])
            parsed.append((dt, close_val))

    if not parsed:
        snippet = " ".join(lines[0].strip().split())[:120]
        return None, None, False, f"chybí platné zavírací ceny ({snippet})"

    closes = pd.Series([p[1] for p in parsed], dtype="float64")
    last_dt, last_price = parsed[-1]
    rsi = _rsi14(closes)

    if last_dt is None:
        return last_price, rsi, False, "neznámé datum posledního baru"

    age_days = (now_utc.date() - last_dt.date()).days
    if age_days < 0:
        return last_price, rsi, False, "datum baru v budoucnu"
    if age_days > MAX_STALE_DAYS_MARKET:
        return last_price, rsi, False, f"bar starý {age_days} dní ({last_dt.date()})"

    return last_price, rsi, True, f"stooq bar {last_dt.date()}"


def _fetch_yahoo_chart(ticker: str, now_utc: datetime) -> tuple[float | None, float | None, bool, str]:
    encoded = urllib.parse.quote(ticker, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=3mo&interval=1d"
    payload = json.loads(_http_get_text(url))
    result = ((payload.get("chart") or {}).get("result") or [None])[0]
    if not result:
        return None, None, False, "prázdná odpověď Yahoo"

    timestamps = result.get("timestamp") or []
    quote = (((result.get("indicators") or {}).get("quote")) or [{}])[0]
    closes_raw = quote.get("close") or []

    pairs: list[tuple[int, float]] = []
    for ts, c in zip(timestamps, closes_raw):
        if ts is not None and c is not None:
            try:
                pairs.append((int(ts), float(c)))
            except (TypeError, ValueError):
                continue

    if not pairs:
        return None, None, False, "chybí zavírací ceny Yahoo"

    closes = pd.Series([p[1] for p in pairs], dtype="float64")
    last_dt = datetime.fromtimestamp(pairs[-1][0], tz=timezone.utc)
    rsi = _rsi14(closes)
    age_days = (now_utc.date() - last_dt.date()).days

    if age_days < 0:
        return float(closes.iloc[-1]), rsi, False, "datum Yahoo v budoucnu"
    if age_days > MAX_STALE_DAYS_MARKET:
        return float(closes.iloc[-1]), rsi, False, f"yahoo bar starý {age_days} dní ({last_dt.date()})"

    return float(closes.iloc[-1]), rsi, True, f"yahoo bar {last_dt.date()}"


def _fetch_frankfurter_eurusd(now_utc: datetime) -> tuple[float | None, float | None, bool, str]:
    url = "https://api.frankfurter.app/latest?from=EUR&to=USD"
    data = json.loads(_http_get_text(url))
    rate = (data.get("rates") or {}).get("USD")
    date_raw = data.get("date")
    if rate is None or not date_raw:
        return None, None, False, "neplatná odpověď Frankfurter"

    last_dt = _parse_bar_date(str(date_raw))
    price = float(rate)
    if last_dt is None:
        return price, None, False, "neznámé datum Frankfurter"

    age_days = (now_utc.date() - last_dt.date()).days
    if age_days > MAX_STALE_DAYS_MARKET:
        return price, None, False, f"frankfurter starý {age_days} dní ({last_dt.date()})"

    return price, None, True, f"frankfurter {last_dt.date()}"


def _fetch_coingecko(coin_id: str, now_utc: datetime) -> tuple[float | None, float | None, bool, str]:
    url = f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart?vs_currency=usd&days=30&interval=daily"
    data = json.loads(_http_get_text(url))
    prices_raw = data.get("prices", [])
    valid = [p for p in prices_raw if isinstance(p, list) and len(p) == 2]
    if not valid:
        return None, None, False, "prázdná odpověď CoinGecko"

    closes = pd.Series([float(p[1]) for p in valid], dtype="float64")
    last_ts_ms = float(valid[-1][0])
    last_dt = datetime.fromtimestamp(last_ts_ms / 1000.0, tz=timezone.utc)
    rsi = _rsi14(closes)

    age_days = (now_utc - last_dt).total_seconds() / 86400.0
    if age_days > MAX_STALE_DAYS_CRYPTO:
        return float(closes.iloc[-1]), rsi, False, f"data stará {age_days:.1f} dne"

    return float(closes.iloc[-1]), rsi, True, f"coingecko utc {last_dt.date()}"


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


def fetch_market_data(logs_dir: Path = Path("data_logs")) -> Path:
    logs_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    day_tag = now.strftime("%Y%m%d")
    date_str = now.strftime("%Y-%m-%d")
    out_file = logs_dir / f"trade_orders_{day_tag}.csv"

    fallback = _load_fallback_map(logs_dir)
    records = []

    for cfg in ASSETS:
        sym = cfg["symbol"]
        price = None
        rsi = None
        is_fresh = False
        notes: list[str] = []

        if cfg.get("coingecko"):
            try:
                price, rsi, is_fresh, note = _fetch_coingecko(cfg["coingecko"], now)
                notes.append(note)
            except Exception as exc:
                notes.append(f"coingecko chyba: {exc}")
        else:
            if cfg.get("stooq"):
                try:
                    p, r, ok, note = _fetch_stooq(cfg["stooq"], now)
                    notes.append(note)
                    if p is not None:
                        price, rsi, is_fresh = p, r, ok
                except Exception as exc:
                    notes.append(f"stooq chyba: {exc}")

            if not is_fresh and cfg.get("yahoo"):
                try:
                    p, r, ok, note = _fetch_yahoo_chart(cfg["yahoo"], now)
                    notes.append(note)
                    if p is not None and (ok or price is None):
                        price = p
                        if r is not None:
                            rsi = r
                        is_fresh = ok
                except Exception as exc:
                    notes.append(f"yahoo chyba: {exc}")

            if not is_fresh and cfg.get("frankfurter"):
                try:
                    p, r, ok, note = _fetch_frankfurter_eurusd(now)
                    notes.append(note)
                    if p is not None and (ok or price is None):
                        price = p
                        if r is not None:
                            rsi = r
                        is_fresh = ok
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

    pd.DataFrame(records).to_csv(out_file, index=False)
    print(f"Zapsáno {len(records)} položek do {out_file}")
    return out_file


if __name__ == "__main__":
    fetch_market_data(Path("data_logs"))
