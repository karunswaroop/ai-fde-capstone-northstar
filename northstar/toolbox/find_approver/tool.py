from northstar.harness.routing import find_staff, on_leave
from northstar.toolbox import ToolError


def run(s, role, jurisdiction):
    p = find_staff(s.sandbox, role, jurisdiction)
    if not p:
        raise ToolError(f"Nobody active with role {role}.", "Escalate to the VP of Operations queue.")
    return {
        "staff_id": p["staff_id"], "name": p["full_name"], "role": p["role"], "hub": p["primary_hub"],
        "max_credit_approval_usd": float(p["max_credit_approval_usd"]),
        "away": [{"staff_id": a["staff_id"], "name": a["full_name"], "status": a["availability_status"]}
                 for a in on_leave(s.sandbox, role, jurisdiction)],
    }
