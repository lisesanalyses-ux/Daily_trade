from datetime import datetime, timezone
import json
from pathlib import Path
import pandas as pd


def _read_table(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, sep=None, engine="python")


def _pick_col(df: pd.DataFrame, candidates: list[str], default: str = "") -> pd.Series:
    for col in candidates:
        if col in df.columns:
            return df[col]
    return pd.Series([default] * len(df), index=df.index)


def evaluate_sl_tp(
    logs_dir: Path = Path("data_logs"),
    out_csv: Path | None = None,
    out_json: Path = Path("docs/data.json"),
) -> Path:
    snapshots = sorted(logs_dir.glob("trade_orders_*.csv"))
    if not snapshots:
        raise FileNotFoundError(f"Nenalezeny žádné trade_orders_*.csv v {logs_dir}")

    latest = snapshots[-1]
    df = _read_table(latest).fillna("")
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    symbol = _pick_col(df, ["Aktivum", "Symbol", "Pair"])
    datum = _pick_col(df, ["Datum_dat", "Date", "Side"])
    cena = _pick_col(df, ["Cena", "Price"])
    sl_short = _pick_col(df, ["SL_short", "Dist_SL_pct", "SL"])
    sl_long = _pick_col(df, ["SL_long", "Dist_TP_pct", "TP"])
    kos = _pick_col(df, ["Kos", "Regime", "Status"])
    cerstva = _pick_col(df, ["Cerstva_data", "Fresh"])
    max_r = _pick_col(df, ["Max_ztrata_R", "Max_R"])

    eval_df = pd.DataFrame({
        "timestamp_utc": now_iso,
        "source_file": latest.name,
        "Aktivum": symbol,
        "Datum_dat": datum,
        "Cena": cena,
        "SL_short": sl_short,
        "SL_long": sl_long,
        "Kos": kos,
        "Cerstva_data": cerstva,
        "Max_ztrata_R": max_r,
    })

    eval_path = out_csv if out_csv is not None else (logs_dir / "sl_tp_eval.csv")
    eval_path.parent.mkdir(parents=True, exist_ok=True)

    if eval_path.exists() and eval_path.stat().st_size > 0:
        existing = _read_table(eval_path).fillna("")
        combined = pd.concat([existing, eval_df], ignore_index=True)
        combined = combined.drop_duplicates(
            subset=["source_file", "Aktivum", "Datum_dat", "Cena", "Kos"],
            keep="last",
        )
    else:
        combined = eval_df

    combined.to_csv(eval_path, index=False)

    rows = []
    for _, r in df.tail(50).iterrows():
        kos_val = str(r.get("Kos") or "")
        fresh_val = str(r.get("Cerstva_data") or "")
        is_opportunity = (
            kos_val not in ("", "MACRO_FILTER")
            and fresh_val.lower() in ("true", "1", "yes")
        )
        rows.append({
            "symbol": str(r.get("Aktivum") or r.get("Symbol") or r.get("Pair") or ""),
            "date": str(r.get("Datum_dat") or ""),
            "price": str(r.get("Cena") or ""),
            "sl_short": str(r.get("SL_short") or ""),
            "sl_long": str(r.get("SL_long") or ""),
            "status": kos_val,
            "fresh": fresh_val,
            "max_r": str(r.get("Max_ztrata_R") or ""),
            "opportunity": is_opportunity,
        })

    out_json.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": now_iso,
        "source_file": latest.name,
        "opportunities_count": sum(1 for item in rows if item["opportunity"]),
        "rows": rows,
    }
    out_json.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    print(f"Uloženo: {eval_path} (řádků: {len(combined)}) a {out_json}")
    return eval_path


if __name__ == "__main__":
    evaluate_sl_tp(Path("data_logs"))
