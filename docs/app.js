(() => {
  const DATA_URL = "data.json";
  const PERF_URL = "performance.json";

  const UNDERVALUED_DISCOUNT_MIN = 15;
  const UNDERVALUED_PE_MAX = 15;
  const UNDERVALUED_PB_MAX = 2;

  function toNum(val) {
    if (val === null || val === undefined || val === "" || val === "—") return null;
    const n = Number(String(val).replace(",", ".").replace("%", "").trim());
    return Number.isFinite(n) ? n : null;
  }

  function fmt(val, suffix = "", decimals = null) {
    const n = toNum(val);
    if (n === null) return "—";
    return `${decimals !== null ? n.toFixed(decimals) : n}${suffix}`;
  }

  function esc(val) {
    return String(val ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function isMacro(item) {
    const status = String(item.status || "").toUpperCase();
    return status === "MACRO_FILTER" || item.side === "WAIT" || item.opportunity === false;
  }

  function isUndervalued(item) {
    if (typeof item.undervalued === "boolean") return item.undervalued;
    if (typeof item.is_undervalued === "boolean") return item.is_undervalued;

    const d = toNum(item.discount_pct);
    const pe = toNum(item.pe);
    const pb = toNum(item.pb);

    const byDiscount = d !== null && d >= UNDERVALUED_DISCOUNT_MIN;
    const byMultiples =
      pe !== null && pb !== null && pe <= UNDERVALUED_PE_MAX && pb <= UNDERVALUED_PB_MAX;
    return byDiscount || byMultiples;
  }

  function getDataBadge(item) {
    if (item.fresh === false) {
      return { text: "NEČERSTVÁ DATA", cls: "badge-stale", when: "Vynechat (nečerstvá data)" };
    }
    if (isMacro(item)) {
      return { text: "MAKRO FILTR · DATA ČERSTVÁ", cls: "badge-macro", when: "Vynechat (makro filtr)" };
    }
    return {
      text: "ČERSTVÁ DATA",
      cls: "badge-fresh",
      when: item.entry_timing || "Dnes / nejbližší seance",
    };
  }

  function renderValueBadge(item) {
    if (!isUndervalued(item)) return "";
    const title = esc(item.value_reason || "Splněna heuristika podhodnocení");
    return `<span class="badge badge-value" title="${title}">VALUE</span>`;
  }

  function renderCard(item) {
    const macro = isMacro(item);
    const badge = getDataBadge(item);
    const valueBadge = renderValueBadge(item);

    return `
      <article class="signal-card ${macro ? "is-filtered" : "is-active"}">
        <div class="card-head">
          <h3>${esc(item.symbol)}</h3>
          <div class="card-badges">
            <span class="badge ${badge.cls}">${esc(badge.text)}</span>
            ${valueBadge}
          </div>
        </div>
        <div class="card-signal-line">${esc(item.action || (macro ? "FILTR / NEOBCHODOVAT" : `VSTUP ${item.side || ""}`))}</div>
        <div class="card-levels">
          <div><span>Vstup</span><strong>${esc(item.entry_zone || fmt(item.price))}</strong></div>
          <div><span>SL</span><strong>${esc(fmt(item.stop_loss))}</strong></div>
          <div><span>TP</span><strong>${esc(fmt(item.take_profit))}</strong></div>
        </div>
        <div class="card-metrics">
          <div class="metric"><span class="metric-label">R:R</span><strong class="metric-val">${esc(fmt(item.rr, "", 2))}</strong></div>
          <div class="metric"><span class="metric-label">Skóre</span><strong class="metric-val">${esc(fmt(item.score, "", 0))}</strong></div>
          <div class="metric"><span class="metric-label">P/E</span><strong class="metric-val">${esc(fmt(item.pe, "", 1))}</strong></div>
          <div class="metric"><span class="metric-label">P/B</span><strong class="metric-val">${esc(fmt(item.pb, "", 2))}</strong></div>
          <div class="metric"><span class="metric-label">Sleva %</span><strong class="metric-val">${esc(fmt(item.discount_pct, "%", 0))}</strong></div>
        </div>
        <p class="card-when">Kdy: ${esc(badge.when)}</p>
        <p class="card-meta">Režim: ${esc(item.status || "—")} · Fresh: ${item.fresh === false ? "false" : "true"}</p>
      </article>
    `;
  }

  function renderRow(item) {
    const macro = isMacro(item);
    const badge = getDataBadge(item);
    const undervalued = isUndervalued(item);
    const quality = macro
      ? "FILTR"
      : undervalued
        ? `${item.quality || "KVALITNÍ SETUP"} · VALUE`
        : (item.quality || "KVALITNÍ SETUP");

    return `
      <tr class="${macro ? "row-filtered" : "row-active"}">
        <td><strong>${esc(item.symbol)}</strong></td>
        <td>${esc(item.action || (macro ? "FILTR / NEOBCHODOVAT" : `VSTUP ${item.side || ""}`))}</td>
        <td><span class="badge ${badge.cls}">${esc(badge.text)}</span></td>
        <td>${esc(item.entry_zone || fmt(item.price))}</td>
        <td>${esc(badge.when)}</td>
        <td>${esc(fmt(item.stop_loss))}</td>
        <td>${esc(fmt(item.take_profit))}</td>
        <td>${esc(fmt(item.rr, "", 2))}</td>
        <td>${esc(fmt(item.pe, "", 1))}</td>
        <td>${esc(fmt(item.pb, "", 2))}</td>
        <td>${esc(fmt(item.discount_pct, "%", 0))}</td>
        <td>${esc(fmt(item.score, "", 0))}</td>
        <td>${esc(quality)}</td>
      </tr>
    `;
  }

  async function init() {
    const cardsEl = document.getElementById("signals-cards");
    const bodyEl = document.getElementById("signals-table-body");
    if (!cardsEl || !bodyEl) return;

    const res = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-store" });
    const data = await res.json();
    const signals = Array.isArray(data.signals) ? data.signals : [];

    const activeCount = signals.filter((s) => !isMacro(s) && s.fresh !== false).length;
    const undervaluedCount = signals.filter((s) => isUndervalued(s)).length;
    const macroCount = signals.filter((s) => isMacro(s) && s.fresh !== false).length;
    const staleCount = signals.filter((s) => s.fresh === false).length;

    const setText = (id, v) => {
      const el = document.getElementById(id);
      if (el) el.textContent = String(v);
    };

    setText("updated-at", data.updated_at || "—");
    setText("source-file", data.source_file || "—");
    setText("kpi-active", activeCount);
    setText("kpi-undervalued", undervaluedCount);
    setText("kpi-total", signals.length);
    setText("kpi-filters", `${macroCount} makro / ${staleCount} stale`);

    let filter = "all";
    const draw = () => {
      let list = signals;
      if (filter === "signals") list = signals.filter((s) => !isMacro(s) && s.fresh !== false);
      if (filter === "undervalued") list = signals.filter((s) => isUndervalued(s));
      cardsEl.innerHTML = list.map(renderCard).join("");
      bodyEl.innerHTML = list.map(renderRow).join("");
    };

    document.querySelectorAll("[data-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        filter = btn.dataset.filter || "all";
        document.querySelectorAll("[data-filter]").forEach((b) => b.classList.remove("is-active"));
        btn.classList.add("is-active");
        draw();
      });
    });

    draw();

    try {
      const pRes = await fetch(`${PERF_URL}?t=${Date.now()}`, { cache: "no-store" });
      if (pRes.ok) {
        const perf = await pRes.json();
        const perfEl = document.getElementById("perf-summary");
        if (perfEl) {
          const wr = perf.win_rate != null ? `${(Number(perf.win_rate) * 100).toFixed(1)}%` : "—";
          const er = perf.expectancy_r != null ? `${Number(perf.expectancy_r).toFixed(2)} R` : "—";
          perfEl.textContent = `Win rate: ${wr} · Expectancy: ${er} · Uzavřeno: ${perf.closed_trades ?? 0} · Otevřeno: ${perf.open_count ?? 0}`;
        }
      }
    } catch {}
  }

  document.addEventListener("DOMContentLoaded", init);
})();
