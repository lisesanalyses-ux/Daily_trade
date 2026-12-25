(() => {
  const DATA_URL = "data.json";
  const PERF_URL = "performance.json";

  function isFreshFlag(item) {
    if (typeof item.fresh === "boolean") return item.fresh;
    const raw = String(item.Cerstva_data ?? item.fresh_data ?? "").trim().toLowerCase();
    return raw === "true" || raw === "1" || raw === "yes" || raw === "ano";
  }

  function getRegime(item) {
    return String(item.status ?? item.regime ?? item.Kos ?? "").trim().toUpperCase();
  }

  function toNum(val) {
    if (val === null || val === undefined || val === "" || val === "—") return null;
    const cleaned = String(val).replace(",", ".").replace("%", "").trim();
    const n = Number(cleaned);
    return Number.isFinite(n) ? n : null;
  }

  function fmtMetric(val, suffix = "", decimals = null) {
    const num = toNum(val);
    if (num === null) return "—";
    const base = decimals !== null ? num.toFixed(decimals) : String(num);
    return `${base}${suffix}`;
  }

  function escapeHtml(val) {
    return String(val ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function isMacroFilter(item) {
    const regime = getRegime(item);
    return Boolean(item.is_macro_filter) || regime === "MACRO_FILTER" || item.side === "WAIT";
  }

  function getSignalStatus(item) {
    const fresh = isFreshFlag(item);
    const macro = isMacroFilter(item);

    if (!fresh) {
      return {
        code: "STALE_DATA",
        badgeText: "NEČERSTVÁ DATA",
        badgeClass: "badge-stale",
        signalText: "FILTR / NEČERSTVÁ DATA",
        whenText: "Vynechat (nečerstvá data)",
        canTrade: false,
      };
    }

    if (macro) {
      return {
        code: "MACRO_FILTER_FRESH",
        badgeText: "MAKRO FILTR · DATA ČERSTVÁ",
        badgeClass: "badge-macro",
        signalText: item.action || "FILTR / NEOBCHODOVAT",
        whenText: "Vynechat (makro filtr)",
        canTrade: false,
      };
    }

    const side = String(item.side ?? "LONG").trim().toUpperCase();
    return {
      code: "FRESH",
      badgeText: "ČERSTVÁ DATA",
      badgeClass: "badge-fresh",
      signalText: item.action || `VSTUP ${side}`,
      whenText: item.entry_timing || item.when_label || "Dnes / nejbližší seance",
      canTrade: item.opportunity !== false,
    };
  }

  function isUndervalued(item) {
    if (typeof item.undervalued === "boolean") return item.undervalued;
    if (typeof item.is_undervalued === "boolean") return item.is_undervalued;
    const discount = toNum(item.discount_pct ?? item.Sleva_pct);
    const pe = toNum(item.pe ?? item.PE);
    const pb = toNum(item.pb ?? item.PB);
    return (discount !== null && discount >= 15) || (pe !== null && pe <= 15 && pb !== null && pb <= 2);
  }

  function getEntryZone(item) {
    if (item.entry_zone && String(item.entry_zone).trim() !== "") {
      return String(item.entry_zone).trim();
    }
    const low = toNum(item.entry_low);
    const high = toNum(item.entry_high);
    if (low !== null && high !== null) return `${low} – ${high}`;
    const price = toNum(item.price ?? item.Cena);
    return price !== null ? String(price) : "—";
  }

  function getMetricsList(item) {
    return [
      { key: "rr", label: "R:R", value: fmtMetric(item.rr ?? item.RR, "", 2) },
      { key: "score", label: "Skóre", value: fmtMetric(item.score ?? item.Skore, "", 0) },
      { key: "pe", label: "P/E", value: fmtMetric(item.pe ?? item.PE, "", 1) },
      { key: "pb", label: "P/B", value: fmtMetric(item.pb ?? item.PB, "", 2) },
      { key: "discount", label: "Sleva %", value: fmtMetric(item.discount_pct ?? item.Sleva_pct, "%", 0) },
    ];
  }

  function renderSignalCard(item) {
    const status = getSignalStatus(item);
    const metrics = getMetricsList(item);
    const regime = getRegime(item) || "—";
    const symbol = escapeHtml(item.symbol ?? item.Aktivum ?? "UNKNOWN");
    const entry = escapeHtml(getEntryZone(item));
    const sl = escapeHtml(fmtMetric(item.stop_loss ?? item.sl ?? item.SL_long));
    const tp = escapeHtml(fmtMetric(item.take_profit ?? item.tp ?? item.SL_short));
    const valueTag = isUndervalued(item) ? `<span class="badge badge-value">VALUE</span>` : "";

    const metricsHtml = metrics
      .map(
        (m) =>
          `<div class="metric"><span class="metric-label">${escapeHtml(m.label)}</span><strong class="metric-val">${escapeHtml(m.value)}</strong></div>`
      )
      .join("");

    return `
      <article class="signal-card ${status.canTrade ? "is-active" : "is-filtered"}">
        <div class="card-head">
          <h3>${symbol}</h3>
          <div class="card-badges">
            <span class="badge ${status.badgeClass}">${escapeHtml(status.badgeText)}</span>
            ${valueTag}
          </div>
        </div>
        <div class="card-signal-line">${escapeHtml(status.signalText)}</div>
        <div class="card-levels">
          <div><span>Vstup</span><strong>${entry}</strong></div>
          <div><span>SL</span><strong>${sl}</strong></div>
          <div><span>TP</span><strong>${tp}</strong></div>
        </div>
        <div class="card-metrics">${metricsHtml}</div>
        <p class="card-when">Kdy: ${escapeHtml(status.whenText)}</p>
        <p class="card-meta">Režim: ${escapeHtml(regime)} · Stav dat: ${escapeHtml(status.code)}</p>
      </article>
    `;
  }

  function renderSummaryRow(item) {
    const status = getSignalStatus(item);
    const metricsMap = Object.fromEntries(getMetricsList(item).map((m) => [m.key, m.value]));
    const symbol = escapeHtml(item.symbol ?? item.Aktivum ?? "UNKNOWN");
    const entry = escapeHtml(getEntryZone(item));
    const sl = escapeHtml(fmtMetric(item.stop_loss ?? item.sl ?? item.SL_long));
    const tp = escapeHtml(fmtMetric(item.take_profit ?? item.tp ?? item.SL_short));
    const quality = status.canTrade
      ? isUndervalued(item)
        ? `${item.quality || "KVALITNÍ SETUP"} · VALUE`
        : (item.quality || "KVALITNÍ SETUP")
      : (item.quality || "FILTR");

    return `
      <tr class="${status.canTrade ? "row-active" : "row-filtered"}">
        <td><strong>${symbol}</strong></td>
        <td>${escapeHtml(status.signalText)}</td>
        <td><span class="badge ${status.badgeClass}">${escapeHtml(status.badgeText)}</span></td>
        <td>${entry}</td>
        <td>${escapeHtml(status.whenText)}</td>
        <td>${sl}</td>
        <td>${tp}</td>
        <td>${escapeHtml(metricsMap.rr)}</td>
        <td>${escapeHtml(metricsMap.pe)}</td>
        <td>${escapeHtml(metricsMap.pb)}</td>
        <td>${escapeHtml(metricsMap.discount)}</td>
        <td>${escapeHtml(metricsMap.score)}</td>
        <td>${escapeHtml(quality)}</td>
      </tr>
    `;
  }

  function applyFilter(items, mode) {
    if (mode === "signals") return items.filter((it) => getSignalStatus(it).canTrade);
    if (mode === "undervalued") return items.filter((it) => isUndervalued(it));
    return items;
  }

  function renderKpis(payload, items) {
    const activeCount = items.filter((it) => getSignalStatus(it).canTrade).length;
    const undervaluedCount = items.filter((it) => isUndervalued(it)).length;
    const macroCount = items.filter((it) => getSignalStatus(it).code === "MACRO_FILTER_FRESH").length;
    const staleCount = items.filter((it) => getSignalStatus(it).code === "STALE_DATA").length;

    const setText = (id, text) => {
      const el = document.getElementById(id);
      if (el) el.textContent = String(text);
    };

    const updatedAt = payload.updated_at || payload.generated_at || "—";
    setText("updated-at", updatedAt);
    setText("source-file", payload.source_file || "—");
    setText("kpi-active", payload.opportunities_count ?? activeCount);
    setText("kpi-undervalued", payload.undervalued_count ?? undervaluedCount);
    setText("kpi-total", items.length);
    setText("kpi-filters", `${macroCount} makro / ${staleCount} stale`);
  }

  function renderPerformance(perf) {
    const el = document.getElementById("perf-summary");
    if (!el || !perf) return;
    const winRate = perf.win_rate != null ? `${(Number(perf.win_rate) * 100).toFixed(1)}%` : "—";
    const expR = perf.expectancy_r != null ? `${Number(perf.expectancy_r).toFixed(2)} R` : "—";
    el.textContent = `Win rate: ${winRate} · Expectancy: ${expR} · Uzavřeno: ${perf.closed_trades ?? 0} · Otevřeno: ${perf.open_count ?? 0}`;
  }

  async function init() {
    const cardsEl = document.getElementById("signals-cards");
    const tableBodyEl = document.getElementById("signals-table-body");
    if (!cardsEl || !tableBodyEl) return;

    const res = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-store" });
    const payload = await res.json();
    const items = Array.isArray(payload.signals) ? payload.signals : [];

    let currentFilter = "all";
    const redraw = () => {
      const filtered = applyFilter(items, currentFilter);
      cardsEl.innerHTML = filtered.map(renderSignalCard).join("");
      tableBodyEl.innerHTML = filtered.map(renderSummaryRow).join("");
    };

    document.querySelectorAll("[data-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        currentFilter = btn.getAttribute("data-filter") || "all";
        document.querySelectorAll("[data-filter]").forEach((b) => b.classList.remove("is-active"));
        btn.classList.add("is-active");
        redraw();
      });
    });

    renderKpis(payload, items);
    redraw();

    try {
      const pRes = await fetch(`${PERF_URL}?t=${Date.now()}`, { cache: "no-store" });
      if (pRes.ok) renderPerformance(await pRes.json());
    } catch {
      // performance.json nemusí existovat při prvním běhu
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
