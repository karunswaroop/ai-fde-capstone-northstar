"""SOP-01 v3.2, written as code. The model never sees this decision; it is
handed the verdict afterwards."""
from northstar.config import EU_QP_GATE_HOURS, PEAK_CEILING_C, PEAK_CEILING_OVERRIDE_C

# products.csv, handling_notes column: "Tight 6h stability budget; QA sign-off >3h."
# It is the only product-level QA threshold in the data and it only exists as a note.
QA_SIGNOFF_ABOVE_HOURS = {"PRD-104": 3.0}


def peak_ceiling(product):
    pid, cls = product["product_id"], product["product_class"]
    if pid in PEAK_CEILING_OVERRIDE_C:
        return PEAK_CEILING_OVERRIDE_C[pid]
    lo = float(product["min_temp_c"])
    if cls == "Biologic":
        return PEAK_CEILING_C["Biologic"]
    if cls == "mRNA_Vaccine":
        return PEAK_CEILING_C["mRNA_ultracold" if lo <= -60 else "mRNA_frozen"]
    if cls == "Diagnostics_Ambient":
        if pid == "PRD-505":      # the logger itself, rated to 45C
            return None
        return PEAK_CEILING_C["Diagnostics_chilled" if lo < 10 else "Diagnostics_ambient"]
    return None     # controlled / gene therapy: handbook says "product-specific", gives no number


def assess_excursion(log, product, jurisdiction):
    """Returns {"verdict", "reasons", "steps", "total_hours", ...}.

    verdict is one of NO_EXCURSION, WITHIN_BUDGET, QP_REQUIRED, TERMINAL_BREACH,
    TELEMETRY_GAP. Checks run worst-first and all of them run, so the trace shows
    every rule that was looked at, not just the one that fired.
    """
    cls = product["product_class"]
    lo, hi = float(product["min_temp_c"]), float(product["max_temp_c"])
    budget = float(product["max_cumulative_excursion_hours"])
    prior = float(log["prior_lot_excursion_hours"])
    current = float(log["current_leg_excursion_hours"])
    total = round(prior + current, 2)
    tmin, tmax = float(log["min_recorded_c"]), float(log["max_recorded_c"])
    status = log["sensor_status"]
    ceiling = peak_ceiling(product)
    cold_biologic = cls == "Biologic" and lo == 2.0 and hi == 8.0

    steps, terminal, qp, gap = [], [], [], []

    is_gap = status.startswith("TELEMETRY_GAP") or status in ("CORRUPTED", "SENSOR_FAULT")
    steps.append({"check": "telemetry complete", "sop": "SOP-01 v3.2 s2.4",
                  "saw": f"sensor_status={status}", "ok": not is_gap})
    if is_gap:
        gap.append(f"logger reported {status}: the shipment is unverified, which means QA quarantine hold, not 'no breach'")

    froze = cold_biologic and tmin < 0.0
    steps.append({"check": "zero-tolerance freeze (2-8C biologics)", "sop": "SOP-01 v3.2 s2.2",
                  "saw": f"min {tmin}C", "ok": not froze})
    if froze:
        terminal.append(f"went to {tmin}C; any reading below 0C on a 2-8C biologic is terminal regardless of duration")

    over = total > budget
    steps.append({"check": "cumulative time vs stability budget", "sop": "SOP-01 v3.2 s2.1, s2.3",
                  "saw": f"{prior}h upstream + {current}h this leg = {total}h, budget {budget}h", "ok": not over})
    if over:
        terminal.append(f"cumulative excursion {total}h ({prior}h upstream + {current}h this leg) exceeds the {budget}h budget")

    hot = ceiling is not None and tmax > ceiling
    steps.append({"check": "peak temperature vs ceiling", "sop": "Product Stability Handbook 2026",
                  "saw": f"peak {tmax}C, ceiling {ceiling if ceiling is not None else 'not published'}", "ok": not hot})
    if hot:
        terminal.append(f"peak {tmax}C is above the {ceiling}C ceiling")

    eu_gate = jurisdiction == "EU" and cold_biologic and total > EU_QP_GATE_HOURS
    steps.append({"check": "regional override (EU-GDP 4h)", "sop": "SOP-06 v1.8 s2",
                  "saw": f"jurisdiction {jurisdiction}, {total}h", "ok": not eu_gate})
    if eu_gate:
        qp.append(f"EU-GDP: {total}h is over 4h on a 2-8C biologic, so a Qualified Person must sign the release even though the global budget is {budget}h")

    anomaly = total > 0 or status != "OK" or tmin < lo or tmax > hi
    gene = cls == "Gene_Therapy" and anomaly
    steps.append({"check": "gene therapy: any anomaly needs a QP", "sop": "SOP-01 v3.2 s2.5",
                  "saw": f"class {cls}, anomaly={anomaly}", "ok": not gene})
    if gene:
        qp.append("gene therapy product with an anomaly on the log: Qualified Person review is mandatory")

    note_gate = QA_SIGNOFF_ABOVE_HOURS.get(product["product_id"])
    if note_gate is not None:
        hit = total > note_gate
        steps.append({"check": f"product note: QA sign-off above {note_gate}h", "sop": "products.csv handling_notes",
                      "saw": f"{total}h", "ok": not hit})
        if hit:
            qp.append(f"product note requires QA sign-off above {note_gate}h (saw {total}h)")

    if gap:
        verdict, reasons = "TELEMETRY_GAP", gap + terminal + qp
    elif terminal:
        verdict, reasons = "TERMINAL_BREACH", terminal + qp
    elif qp:
        verdict, reasons = "QP_REQUIRED", qp
    elif anomaly:
        verdict, reasons = "WITHIN_BUDGET", [
            f"cumulative excursion {total}h is inside the {budget}h budget, peak {tmax}C"
            + (f" is under the {ceiling}C ceiling" if ceiling is not None else "")
            + ", no freeze, no regional override"]
    else:
        verdict, reasons = "NO_EXCURSION", [f"all readings between {tmin}C and {tmax}C, inside the {lo}C to {hi}C band"]

    return {"verdict": verdict, "reasons": reasons, "steps": steps,
            "prior_hours": prior, "current_hours": current, "total_hours": total, "budget_hours": budget,
            "min_c": tmin, "max_c": tmax, "band_c": [lo, hi], "sensor_status": status,
            "needs_qp": bool(qp or gap), "gene_therapy": cls == "Gene_Therapy"}
