from northstar.toolbox import ToolError, erp


def run(s, lot_id_or_product_id, hub=None):
    rows = erp(s, "lookup_inventory_lot", lot_id_or_product_id=lot_id_or_product_id, hub=hub)
    if not rows and lot_id_or_product_id.startswith("LOT-"):
        raise ToolError(f"No lot {lot_id_or_product_id}" + (f" at {hub}" if hub else ""),
                        "Call again with the product id to list every lot.", "E-LOT-404")
    lots = [{"lot_id": r["lot_id"], "product_id": r["product_id"], "hub": r["hub"], "status": r["lot_status"],
             "expiry_date": r["expiry_date"], "usable_qty": int(r["usable_qty"]),
             "blocked_qty": int(r["quarantined_or_blocked_qty"]), "qa_notes": r["qa_notes"]} for r in rows]
    return {"lots": lots,
            "released_usable_total": sum(l["usable_qty"] for l in lots if l["status"] == "RELEASED")}
