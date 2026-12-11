from northstar.toolbox import erp


def run(s, shipment_id):
    r = erp(s, "lookup_shipment", shipment_id=shipment_id)
    return {
        "shipment_id": r["shipment_id"], "account_id": r["account_id"], "product_id": r["product_id"],
        "lot_id": r["lot_id"], "origin_hub": r["origin_hub"], "carrier": r["carrier"],
        "quantity": int(r["quantity"]), "order_value_usd": float(r["order_value_usd"]),
        "ship_date": r["ship_date"], "status": r["shipment_status"],
        "subrogation_open": r["subrogation_open"] == "true", "sensor_log_id": r["sensor_log_id"],
        "rerouted_to": r.get("rerouted_to"),
    }
