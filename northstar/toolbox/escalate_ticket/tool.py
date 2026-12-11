from northstar.toolbox import erp


def run(s, ticket_id, target_staff_id, target_queue, priority, summary, evidence_refs=None):
    erp(s, "lookup_staff", staff_id=target_staff_id)
    r = erp(s, "escalate_ticket", ticket_id=ticket_id, target_queue=f"{target_queue}:{target_staff_id}",
            priority=priority, summary=summary, evidence_refs=evidence_refs or [])
    return {"ref": r["ref"], "routed_to": target_staff_id, "queue": target_queue, "priority": priority}
