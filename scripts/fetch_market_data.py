from datetime import datetime, timezone
import json
from pathlib import Path
import urllib.request
import pandas as pd

ASSETS = [
    {"symbol": "Bitcoin", "stooq": None, "coingecko": "bitcoin", "regime": "HIGH_VOL_TACTICAL", "pe": "", "pb": "", "discount": 22.0, "sl_pct": 7.5, "tp_pct": 9.0},
    {"symbol": "Crude Oil", "stooq": "cl.f", "coingecko": None, "regime": "BEAR_TREND", "pe": 11.5, "pb": 1.40, "discount": 16.0, "sl_pct": 5.2, "tp_pct": 5.8},
    {"symbol": "S&P 500", "stooq": "^spx", "coingecko": None, "regime": "WATCH_RECLAIM", "pe": 21.0, "pb": 4.20, "discount": 5.0, "sl_pct": 2.2, "tp_pct": 3.0},
    {"symbol": "Gold", "stooq": "gc.f", "coingecko": None, "regime": "BEAR_TREND", "pe": "", "pb": "", "discount": 8.0, "sl_pct": 4.3, "tp_pct": 4.5},
    {"symbol": "EUR/USD", "stooq": "eurusd", "coingecko": None, "regime": "BEAR_TREND", "pe": "", "pb": "", "discount": "", "sl_pct": 1.0, "tp_pct": 1.3},
    {"symbol": "DXY", "stooq": "dx.f", "coingecko": None, "regime": "MACRO_FILTER", "pe": "", "pb": "", "discount": "", "sl_pct": "", "tp_pct": ""},
    {"symbol": "VIX", "stooq": "^vix", "coingecko": None, "regime": "MACRO_FILTER", "pe": "", "pb": "", "discount": "", "sl_pct": "", "tp_pct": ""},
]


def _http_get_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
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


def _fetch_stooq(ticker: str) -> tuple[float | None, float | None]:
    url = f"https://stooq.com/q/d/l/?s={ticker}&i=d"
    txt = _http_get_text(url)
    lines = [ln for ln in txt.splitlines() if ln and not ln.startswith("Date,")]
    if not lines:
        return None, None
    rows = []
    for ln in lines[-90:]:
        parts = ln.split(",")
        if len(parts) >= 5:
            try:
                rows.append(float(parts[4]))
            except ValueError:
                pass
    if not rows:
        return None, None
    s = pd.Series(rows, dtype="float64")
    return float(s.iloc[-1]), _rsi14(s)


def _fetch_coingecko(coin_id: str) -> tuple[float | None, float | None]:
    url = f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart?vs_currency=usd&days=30&interval=daily"
    data = json.loads(_http_get_text(url))
    prices = [p[1] for p in data.get("prices", []) if isinstance(p, list) and len(p) == 2]
    if not prices:
        return None, None
    s = pd.Series(prices, dtype="float64")
    return float(s.iloc[-1]), _rsi14(s)


def _load_fallback_map(logs_dir: Path) -> dict[str, dict]:
    snaps = sorted([p for p in logs_dir.glob("trade_orders_*.csv") if p.stat().st_size > 0])
    if not snaps:
        return {}
    df = pd.read_csv(snaps[-1], sep=None, engine="python").fillna("")
    out = {}
    for _, r in df.iterrows():
        sym = str(r.get("Aktivum", "")).strip()
        if sym:
            out[sym] = r.to_dict()
    return out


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
        fresh_flag = "true"

        try:
            if cfg["coingecko"]:
                price, rsi = _fetch_coingecko(cfg["coingecko"])
            elif cfg["stooq"]:
                price, rsi = _fetch_stooq(cfg["stooq"])
        except Exception:
            price, rsi = None, None

        prev = fallback.get(sym, {})
        if price is None and prev.get("Cena") not in ("", None):
            try:
                price = float(str(prev["Cena"]).replace(",", "."))
                fresh_flag = "false"
            except ValueError:
                price = None

        if rsi is None and prev.get("RSI14") not in ("", None):
            try:
                rsi = float(str(prev["RSI14"]).replace(",", "."))
            except ValueError:
                rsi = None

        regime = cfg["regime"]
        sl_long = sl_short = ""
        if price is not None and regime != "MACRO_FILTER":
            sl_pct = float(cfg["sl_pct"] or 3.0) / 100.0
            tp_pct = float(cfg["tp_pct"] or 4.5) / 100.0
            if "BEAR" in regime or "SHORT" in regime:
                sl_short = round(price * (1 + sl_pct), 5)
                sl_long = round(price * (1 - tp_pct), 5)
            else:
                sl_long = round(price * (1 - sl_pct), 5)
                sl_short = round(price * (1 + tp_pct), 5)

        records.append({
            "Aktivum": sym,
            "Datum_dat": date_str,
            "Kos": regime,
            "Cerstva_data": fresh_flag,
            "Cena": round(price, 5) if price is not None else "",
            "SL_long": sl_long,
            "SL_short": sl_short,
            "Dist_SL_pct": cfg["sl_pct"],
            "Dist_TP_pct": cfg["tp_pct"],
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
