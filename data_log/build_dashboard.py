from pathlib import Path
import html
import pandas as pd
from bs4 import BeautifulSoup


def _df_to_styled_html(
    df: pd.DataFrame,
    tight_sl_threshold: float = 1.5,
) -> str:
    table_html = df.to_html(index=False, classes="tbl", border=0)
    if "Dist_SL_pct" not in df.columns:
        return table_html

    soup = BeautifulSoup(table_html, "html.parser")
    table = soup.find("table")
    if not table:
        return table_html

    headers = [th.get_text(strip=True) for th in table.find_all("th")]
    if "Dist_SL_pct" not in headers:
        return table_html

    sl_idx = headers.index("Dist_SL_pct")
    tbody = table.find("tbody")
    if not tbody:
        return table_html

    for tr in tbody.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) <= sl_idx:
            continue
        raw = tds[sl_idx].get_text(strip=True).replace(",", ".")
        try:
            val = float(raw)
        except ValueError:
            continue
        if val < tight_sl_threshold:
            existing = tr.get("class", [])
            tr["class"] = existing + ["tight-sl"]
            tds[sl_idx]["class"] = tds[sl_idx].get("class", []) + ["tight-sl-cell"]

    return str(soup)


def build_dashboard(
    logs_dir: Path,
    out_html: Path = Path("docs/index.html"),
    account_size: float = 10_000.0,
    daily_limit: float = 300.0,
    tight_sl_threshold: float = 1.5,
) -> Path:
    snapshots = sorted(logs_dir.glob("trade_orders_*.csv"))
    if not snapshots:
        raise FileNotFoundError(f"Nenalezeny žádné trade_orders_*.csv v {logs_dir}")

    latest_csv = snapshots[-1]
    df = pd.read_csv(latest_csv)

    bear = df[df.get("Kos") == "BEAR_TREND"] if "Kos" in df.columns else df.iloc[0:0]
    risk_sum = float(bear["Max_ztrata_R"].fillna(0).sum()) if "Max_ztrata_R" in bear.columns else 0.0

    diffs_path = logs_dir / "snapshot_diffs.csv"
    diffs_html = "<p>Zatím bez historie diffů.</p>"
    if diffs_path.exists():
        diffs_df = pd.read_csv(diffs_path).tail(14)
        diffs_html = diffs_df.to_html(index=False, classes="tbl", border=0)

    eval_path = logs_dir / "sl_tp_eval.csv"
    eval_html = "<p>Zatím bez záznamů v <code>sl_tp_eval.csv</code>.</p>"
    tight_count = 0
    if eval_path.exists():
        eval_df = pd.read_csv(eval_path).tail(25)
        if "Dist_SL_pct" in eval_df.columns:
            sl_vals = pd.to_numeric(eval_df["Dist_SL_pct"], errors="coerce")
            tight_count = int((sl_vals < tight_sl_threshold).sum())
        eval_html = _df_to_styled_html(eval_df, tight_sl_threshold=tight_sl_threshold)

    orders_html = _df_to_styled_html(df, tight_sl_threshold=tight_sl_threshold)
    source_name = html.escape(latest_csv.name)

    page = f"""<!doctype html>
<html lang="cs">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Trade Plan Dashboard</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 24px; background: #0f172a; color: #e2e8f0; }}
    .kpis {{ display: flex; gap: 16px; flex-wrap: wrap; margin-bottom: 20px; }}
    .card {{ background: #1e293b; padding: 14px 18px; border-radius: 10px; min-width: 170px; }}
    .card.warn {{ border: 1px solid #f59e0b; background: #2a1d0d; }}
    .tbl {{ width: 100%; border-collapse: collapse; margin: 12px 0 28px; font-size: 13px; }}
    .tbl th, .tbl td {{ padding: 8px 10px; border-bottom: 1px solid #334155; text-align: left; }}
    .tbl th {{ background: #1e293b; position: sticky; top: 0; }}
    tr.tight-sl {{ background: rgba(239, 68, 68, 0.16); }}
    td.tight-sl-cell {{ color: #fca5a5; font-weight: 700; }}
    .meta {{ color: #94a3b8; font-size: 13px; margin-bottom: 16px; }}
    code {{ background: #1e293b; padding: 2px 6px; border-radius: 4px; }}
  </style>
</head>
<body>
  <h1>Trade Plan Dashboard</h1>
  <div class="meta">Zdroj: {source_name} · Práh těsného SL: &lt; {tight_sl_threshold:.1f} %</div>
  <div class="kpis">
    <div class="card"><div>Účet</div><strong>{account_size:,.0f}</strong></div>
    <div class="card"><div>Denní limit</div><strong>{daily_limit:,.0f}</strong></div>
    <div class="card"><div>Riziko BEAR_TREND</div><strong>{risk_sum:,.1f}</strong></div>
    <div class="card"><div>Řádků v plánu</div><strong>{len(df)}</strong></div>
    <div class="card {'warn' if tight_count > 0 else ''}"><div>Těsné SL v eval (&lt; {tight_sl_threshold:.1f}%)</div><strong>{tight_count}</strong></div>
  </div>
  <h2>Aktuální snapshot</h2>
  {orders_html}
  <h2>Vyhodnocení SL / TP (sl_tp_eval.csv)</h2>
  {eval_html}
  <h2>Poslední změny (snapshot_diffs)</h2>
  {diffs_html}
</body>
</html>
"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(page, encoding="utf-8")
    return out_html


if __name__ == "__main__":
    out = build_dashboard(Path("/content/drive/MyDrive/trading_logs"))
    print("Vygenerováno:", out)
