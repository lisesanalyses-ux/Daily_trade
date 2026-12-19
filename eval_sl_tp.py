from datetime import datetime, timezone
from pathlib import Path
import pandas as pd


def evaluate_sl_tp(
    logs_dir: Path = Path("data_logs"),
    out_csv: Path | None = None,
) -> Path:
    snapshots = sorted(logs_dir.glob("trade_orders_*.csv"))
    if not snapshots:
        raise FileNotFoundError(f"Nenalezeny žádné trade_orders_*.csv v {logs_dir}")

    latest = snapshots[-1]
    df = pd.read_csv(latest)

    out = pd.DataFrame()
    out["timestamp_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out["source_file"] = latest.name

    for col in [
        "Symbol",
        "Pair",
        "Kos",
        "Side",
        "Dist_SL_pct",
        "Dist_TP_pct",
        "Max_ztrata_R",
    ]:
        if col in df.columns:
            out[col] = df[col]

    eval_path = out_csv if out_csv is not None else (logs_dir / "sl_tp_eval.csv")
    eval_path.parent.mkdir(parents=True, exist_ok=True)

    if eval_path.exists():
        existing = pd.read_csv(eval_path)
        combined = pd.concat([existing, out], ignore_index=True)
    else:
        combined = out

    combined.to_csv(eval_path, index=False)
    print(f"Uloženo: {eval_path} (řádků celkem: {len(combined)})")
    return eval_path


if __name__ == "__main__":
    evaluate_sl_tp(Path("data_logs"))
