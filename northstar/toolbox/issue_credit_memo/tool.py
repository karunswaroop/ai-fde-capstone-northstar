from northstar.toolbox import erp


def run(s, shipment_id, account_id, amount_usd, reason_code, approver_staff_id,
        secondary_approver_staff_id=None, confirm=False):
    erp(s, "lookup_shipment", shipment_id=shipment_id)
    body = {"shipment_id": shipment_id, "account_id": account_id, "amount_usd": amount_usd, "reason_code": reason_code,
            "approver_staff_id": approver_staff_id, "secondary_approver_staff_id": secondary_approver_staff_id}
    if not confirm:
        return {"preview": True, "would_post": body,
                "summary": f"Credit ${amount_usd:,.2f} to {account_id} for {shipment_id} ({reason_code}), approved by {approver_staff_id}"
                           + (f" and {secondary_approver_staff_id}" if secondary_approver_staff_id else "")}
    r = erp(s, "issue_credit_memo", **body)
    return {"preview": False, "posted": body, "ref": r["ref"], "posted_by": s.user}
