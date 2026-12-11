from northstar.toolbox import erp


def run(s, shipment_id, new_ship_to_address, confirm=False):
    erp(s, "lookup_shipment", shipment_id=shipment_id)
    body = {"shipment_id": shipment_id, "new_ship_to_address": new_ship_to_address, "requested_by": s.user}
    if not confirm:
        return {"preview": True, "would_post": body, "summary": f"Reroute {shipment_id} to {new_ship_to_address}"}
    r = erp(s, "reroute_shipment", **body)
    return {"preview": False, "posted": body, "ref": r["ref"], "posted_by": s.user}
