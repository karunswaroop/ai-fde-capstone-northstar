from northstar.toolbox import erp


def run(s, original_shipment_id, account_id, product_id, lot_id, quantity, ship_to_address,
        approver_staff_id, expedite=False, confirm=False):
    erp(s, "lookup_shipment", shipment_id=original_shipment_id)
    body = {"original_shipment_id": original_shipment_id, "account_id": account_id, "product_id": product_id,
            "lot_id": lot_id, "quantity": quantity, "ship_to_address": ship_to_address, "expedite": expedite}
    if not confirm:
        return {"preview": True, "would_post": body, "approver_staff_id": approver_staff_id,
                "summary": f"Reship {quantity} x {product_id} from {lot_id} to {ship_to_address}"
                           + (" (expedited)" if expedite else "") + f", confirmed by {approver_staff_id}"}
    r = erp(s, "create_reshipment", **body)
    return {"preview": False, "posted": body, "ref": r["ref"], "posted_by": s.user, "confirmed_by": approver_staff_id}
