def build_signal_payload(row: dict) -> dict:
    fresh = str(row.get("Cerstva_data", "")).strip().lower() in {"1", "true", "yes", "ano"}
    regime = str(row.get("Kos") or row.get("regime") or "").strip().upper()
    is_macro = regime == "MACRO_FILTER"

    if not fresh:
        data_status = "STALE_DATA"
        data_label = "nečerstvá data"
        when_label = "Vynechat (nečerstvá data)"
    elif is_macro:
        data_status = "MACRO_FILTER_FRESH"
        data_label = "makro filtr (data čerstvá)"
        when_label = "Vynechat (makro filtr)"
    else:
        data_status = "FRESH"
        data_label = "čerstvá data"
        when_label = row.get("Kdy_vstoupit") or "Dnes / nejbližší seance"

    return {
        "symbol": row.get("Aktivum"),
        "fresh": fresh,
        "regime": regime,
        "is_macro_filter": is_macro,
        "data_status": data_status,
        "data_label": data_label,
        "when_label": when_label,
        "rr": row.get("RR"),
        "score": row.get("Skore"),
        "pe": row.get("PE"),
        "pb": row.get("PB"),
        "discount_pct": row.get("Sleva_pct"),
        # ... zachovej existující pole entry_low, entry_high, sl, tp, side, quality
    }
