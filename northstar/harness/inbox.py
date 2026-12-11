import email
import json
import re

from northstar.config import TICKETS


def load_tickets():
    with open(TICKETS / "tickets_sample_inbox.jsonl") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_emails():
    """The five raw .eml files, turned into the same shape as a Zendesk ticket."""
    out = []
    for path in sorted(TICKETS.glob("*.eml")):
        msg = email.message_from_string(path.read_text())
        body = msg.get_payload()
        sender = re.search(r"<([^>]+)>", msg["From"] or "")
        acc = re.search(r"ACC-\d{3}", body)
        shp = re.search(r"SHP-\d{4}", (msg["Subject"] or "") + body)
        out.append({
            "ticket_id": "EML-" + path.name.split("_")[1], "timestamp": msg["Date"], "channel": "raw_email",
            "account_id": acc.group(0) if acc else "", "shipment_id": shp.group(0) if shp else "",
            "sender": sender.group(1) if sender else (msg["From"] or ""), "subject": msg["Subject"] or "",
            "body": body.strip(), "source_file": path.name,
        })
    return out
