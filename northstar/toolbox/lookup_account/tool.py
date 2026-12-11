from northstar.config import TODAY
from northstar.toolbox import erp


def run(s, account_id):
    r = erp(s, "lookup_account", account_id=account_id)
    return {
        "account_id": r["account_id"], "name": r["account_name"], "type": r["account_type"],
        "parent_account_id": r["parent_account_id"] or None, "tier": r["tier"],
        "jurisdiction": r["jurisdiction"], "licence_id": r["regulatory_licence_id"],
        "licence_status": r["licence_status"], "licence_expiry": r["licence_expiry"],
        "licence_valid_today": r["licence_status"] == "ACTIVE" and r["licence_expiry"] > TODAY.isoformat(),
        "verified_ship_to_address": r["verified_ship_to_address"],
        "contract_ref": r["contract_ref"], "account_status": r["account_status"],
    }
