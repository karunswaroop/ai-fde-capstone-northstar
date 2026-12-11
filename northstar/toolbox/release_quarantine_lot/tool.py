from northstar.toolbox import erp


def run(s, lot_id, qa_approver_staff_id, justification, has_lab_evidence, confirm=False):
    body = {"lot_id": lot_id, "qa_approver_staff_id": qa_approver_staff_id, "justification": justification}
    if not confirm:
        return {"preview": True, "would_post": body, "summary": f"Release {lot_id} from quarantine, signed by {qa_approver_staff_id}"}
    r = erp(s, "release_quarantine_lot", **body)
    return {"preview": False, "posted": body, "ref": r["ref"], "posted_by": s.user}
