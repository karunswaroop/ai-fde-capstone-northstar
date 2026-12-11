"""Who picks it up. Always an ACTIVE person, in the customer's region when there
is one, with the authority the SOP asks for."""
from northstar.config import OPS_LEAD_CREDIT_LIMIT, RESHIP_CONFIRM_ABOVE, TIER1_CREDIT_LIMIT

HUB_REGION = {"US-EWR": "US", "EU-FRA": "EU", "IN-BLR": "IN", "IN-HYD": "IN"}


def find_staff(sb, role=None, jurisdiction=None, flag=None):
    """Active staff matching a role (or a capability flag), same region first."""
    people = [s for s in sb.staff.values() if s["availability_status"] == "ACTIVE"]
    if role:
        people = [s for s in people if s["role"] == role]
    if flag:
        people = [s for s in people if s[flag] == "True"]
    people.sort(key=lambda s: (HUB_REGION[s["primary_hub"]] != jurisdiction, s["staff_id"]))
    return people[0] if people else None


def on_leave(sb, role, jurisdiction):
    return [s for s in sb.staff.values() if s["role"] == role
            and s["availability_status"] != "ACTIVE" and HUB_REGION[s["primary_hub"]] == jurisdiction]


def credit_approvers(sb, total_usd, jurisdiction):
    """SOP-03 v4.0 s1. Returns (approver, second_approver)."""
    if total_usd <= TIER1_CREDIT_LIMIT:
        return find_staff(sb, "Tier1_Support_Agent", jurisdiction), None
    if total_usd <= OPS_LEAD_CREDIT_LIMIT:
        return find_staff(sb, "Ops_Team_Lead", jurisdiction), None
    return find_staff(sb, "Finance_Controller", jurisdiction), find_staff(sb, "VP_Operations", jurisdiction)


def reship_approver(sb, value_usd, jurisdiction):
    """SOP-02 v2.1 s2."""
    role = "Ops_Team_Lead" if value_usd > RESHIP_CONFIRM_ABOVE else "Tier1_Support_Agent"
    return find_staff(sb, role, jurisdiction)


def for_route(sb, route_to, jurisdiction, amount_usd=0):
    """Turn a guardrail's routeTo into actual people."""
    if route_to == "QA":
        return [find_staff(sb, "QA_Qualified_Person", jurisdiction)]
    if route_to == "FINANCE":
        return [find_staff(sb, "Finance_Controller", jurisdiction)]
    if route_to == "CARRIER_CLAIMS":
        return [find_staff(sb, "Carrier_Claims_Specialist", jurisdiction),
                find_staff(sb, "Finance_Controller", jurisdiction)]
    if route_to == "OPS_LEAD":
        return [find_staff(sb, "Ops_Team_Lead", jurisdiction)]
    if route_to == "CONTROLLED":
        return [find_staff(sb, None, jurisdiction, flag="can_approve_controlled_override")]
    if route_to == "CREDIT_AUTHORITY":
        return [p for p in credit_approvers(sb, amount_usd, jurisdiction) if p]
    return []
