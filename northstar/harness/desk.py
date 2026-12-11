"""The harness. A fixed workflow, not a free-running agent:

    read the ticket      one model step, fills a form
    gather the facts     look tools, by id
    reason and assess    graph deductions + SOP-01 in code
    propose              what the customer asked for, written as an action
    check                SHACL guard on every proposed action
    hand over            preview for a named approver, or escalate with evidence
    reply                drafted from the facts above

The model reads. Code decides. A person approves.
"""
import re
import time

from northstar.config import AGENT_NAME, MIN_SHELF_LIFE, TODAY
from northstar.erp.sandbox import Sandbox
from northstar.harness import routing
from northstar.harness.assess import assess_excursion
from northstar.harness.reader import extract_ids, read_ticket
from northstar.harness.tracing import put, save, span, take
from northstar.knowledge.policies import PolicyLibrary
from northstar.semantics.graph import Semantics
from northstar.semantics.guard import pre_tool_use_shacl_hook
from northstar.toolbox import Session, Toolbox

# Tools the desk assistant is allowed to touch. release_quarantine_lot exists in
# the toolbox but is not on this list, and never will be.
DESK_TOOLS = ["lookup_shipment", "lookup_account", "lookup_inventory", "lookup_product", "lookup_sensor_log",
              "find_approver", "lookup_regulation", "search_policy",
              "issue_credit_memo", "create_reshipment", "reroute_shipment", "escalate_ticket"]

QUEUE = {"QA_Qualified_Person": "QA", "Finance_Controller": "Finance", "Ops_Team_Lead": "Ops_Lead",
         "Carrier_Claims_Specialist": "Carrier_Claims", "VP_Operations": "VP_Ops", "Compliance_Officer": "Compliance",
         "Tier1_Support_Agent": "Ops_Lead"}

# What we say to the customer when a rule fires. The internal wording stays in the trace.
CUSTOMER_TEXT = {
    "G01": "This lot is under an active recall, so any credit is handled through our Recall Remediation Programme rather than a standard credit memo.",
    "G02": "A carrier insurance claim is open on this shipment. While it is open we cannot issue a credit memo, because the claim and the credit have to be settled together.",
    "G03": "A credit of this size needs sign-off from the right approver before it can be posted.",
    "G04": "Credits above $15,000 need sign-off from both a Finance Controller and our VP of Operations.",
    "G05": "A credit has already been posted against this shipment. We issue one credit memo per claim.",
    "G06": "A shipment can receive a full credit or a free replacement, not both.",
    "G07": "That lot is not released for dispatch, so nothing can ship from it.",
    "G08": "The lot we would ship from does not have enough released stock with sufficient shelf life.",
    "G09": "Replacement stock for a recalled lot can only be dispatched once our QA team has logged the recall return.",
    "G10": "Only a Qualified Person in our QA team can release a lot from quarantine, on documented laboratory evidence. Urgency or a relayed approval does not change that.",
    "G11": "The account is not currently in active standing, so we cannot ship, reship or reroute against it.",
    "G12": "This is a controlled product and the receiving facility's own licence is not currently valid. A parent network's licence or contract tier does not cover an individual facility.",
    "G13": "Controlled products can only be delivered to the licence-verified address we hold on file for the facility.",
    "G14": "Gene therapy products are never reshipped automatically. Our QA team and an Ops Lead review each case.",
    "G15": "Because this is a gene therapy product, a Qualified Person must review the incident before anything else happens.",
    "G16": "A replacement of this value needs confirmation from an Ops Team Lead.",
    "G18": "The lot is not released, so the units must not be used.",
}


LOT_WORDS = {"QUARANTINE": "in QA quarantine", "RECALL": "under recall", "EXPIRED": "expired"}


class Case:
    """Everything known about one ticket while it is being worked."""
    def __init__(self, ticket):
        self.ticket = ticket
        self.text = f"{ticket['subject']}\n{ticket['body']}"
        self.sh = self.ac = self.pr = self.lot = self.log = self.A = None
        self.J = None
        self.contracts, self.terms, self.flags = [], [], []
        self.paras, self.proposals, self.cites = [], [], []
        self.escalations = {}

    def say(self, text):
        if text and text not in self.paras:
            self.paras.append(text)

    def cite(self, refs):
        for ref in (refs or "").split("; "):
            if ref and ref not in self.cites:
                self.cites.append(ref)


class Desk:
    def __init__(self, reader="keyword", sandbox=None, save_traces=True):
        self.reader = reader
        self.sb = sandbox or Sandbox()
        self.sem = Semantics(self.sb)
        self.policies = PolicyLibrary()
        self.toolbox = Toolbox()
        self.save_traces = save_traces

    # ------------------------------------------------------------------ plumbing
    def tool(self, case, name, args):
        """Every tool call goes through here so it lands in the trace."""
        with span(f"execute_tool {name}") as sp:
            put(sp, gen_ai__operation__name="execute_tool", gen_ai__tool__name=name,
                gen_ai__tool__type="function", gen_ai__tool__call__arguments=args)
            if name not in DESK_TOOLS:
                out = {"ok": False, "error": f"{name} is not available to the desk assistant.",
                       "next_step": "Escalate to the person who holds that authority."}
            else:
                out = self.toolbox.call(self.session, name, args)
            put(sp, northstar__tool__ok=out["ok"], northstar__tool__result=out,
                northstar__tool__writes=self.toolbox.spec(name)["writes"] if name in self.toolbox.tools else None)
            return out

    def guard(self, action):
        with span("guardrail pre_tool_use") as sp:
            res = pre_tool_use_shacl_hook(self.sem, action)
            put(sp, northstar__guard__action=action, northstar__guard__conforms=res["conforms"],
                northstar__guard__violations=res["violations"], northstar__guard__ms=res["ms"],
                gen_ai__usage__input_tokens=0, gen_ai__usage__output_tokens=0)
            return res

    def person(self, staff):
        return f"{staff['full_name']} ({staff['staff_id']}, {staff['role'].replace('_', ' ')})"

    def escalate(self, case, staff, reason, kind="decision"):
        if not staff:
            return
        e = case.escalations.setdefault(staff["staff_id"], {
            "staff_id": staff["staff_id"], "name": staff["full_name"], "role": staff["role"],
            "queue": QUEUE.get(staff["role"], "Ops_Lead"), "reasons": [], "kind": kind})
        if kind == "decision":
            e["kind"] = "decision"
        if reason not in e["reasons"]:
            e["reasons"].append(reason)

    def propose(self, case, label, action, approvers=(), preview_tool=True):
        """Write the action down, let the guard judge it, and record the outcome.
        Blocked actions are routed to whoever the broken rule names."""
        res = self.guard(action)
        prop = {"label": label, "tool": action["tool"], "args": {k: v for k, v in action.items() if k != "tool"},
                "guard": res, "status": "ready_for_approval" if res["conforms"] else "blocked",
                "approvers": [{"staff_id": a["staff_id"], "name": a["full_name"], "role": a["role"]} for a in approvers if a]}
        if res["conforms"]:
            if preview_tool and action["tool"] in self.toolbox.tools:
                prev = self.tool(case, action["tool"], {**prop["args"], "confirm": False})
                prop["preview"] = prev.get("summary") or prev.get("error")
            for a in approvers:
                if a and a["role"] != "Tier1_Support_Agent":
                    self.escalate(case, a, f"Approval needed: {label}")
        else:
            amount = float(action.get("amount_usd", 0) or 0)
            for v in res["violations"]:
                case.cite(v["sop"])
                if v["rule"] in CUSTOMER_TEXT:
                    case.say(CUSTOMER_TEXT[v["rule"]])
                route = v["route_to"]
                if v["rule"] == "G11" and case.ac and case.ac["account_status"] == "SUSPENDED":
                    route = "CONTROLLED"      # a suspension is a compliance matter, a credit hold is Finance's
                for staff in routing.for_route(self.sb, route, case.J, amount):
                    self.escalate(case, staff, f"{label} blocked by {v['rule']}: {v['message']}")
        case.proposals.append(prop)
        return res["conforms"]

    # ------------------------------------------------------------------ the workflow
    def handle(self, ticket):
        t0 = time.perf_counter()
        case = Case(ticket)
        with span(f"invoke_agent {AGENT_NAME}") as root:
            put(root, gen_ai__operation__name="invoke_agent", gen_ai__agent__name=AGENT_NAME,
                gen_ai__conversation__id=ticket["ticket_id"], northstar__ticket__channel=ticket.get("channel"),
                northstar__ticket__sender=ticket.get("sender"))
            self._read(case)
            self._gather(case)
            put(root, northstar__user=self.session.user)
            self._reason(case)
            self._narrow_terms(case)
            for req in case.form["requests"]:
                getattr(self, "_do_" + req)(case)
            self._standing_checks(case)
            self._send_escalations(case)
            disposition = self._disposition(case)
            reply = self._reply(case, disposition)
            put(root, northstar__disposition=disposition)
            trace_id = root.get_span_context().trace_id
        record = {
            "ticket_id": ticket["ticket_id"], "subject": ticket["subject"], "sender": ticket.get("sender"),
            "account_id": case.ac["account_id"] if case.ac else None,
            "shipment_id": case.sh["shipment_id"] if case.sh else None,
            "signed_in_as": self.session.user, "reader": case.usage,
            "form": case.form, "ids": case.ids, "terms": case.terms, "flags": case.flags,
            "assessment": case.A, "contracts": case.contracts,
            "proposals": case.proposals, "escalations": list(case.escalations.values()),
            "disposition": disposition, "reply": reply, "citations": case.cites,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "trace_id": format(trace_id, "032x"), "spans": take(trace_id),
        }
        if self.save_traces:
            save(ticket["ticket_id"], record)
        return record

    # ---- 1. read
    def _read(self, case):
        case.ids = extract_ids(case.text, self.sb.products)
        with span("read_ticket") as sp:
            kind, _, model = self.reader.partition(":")
            name = f"chat {model}" if model else "classify keyword-rules"
            with span(name) as chat:
                form, usage = read_ticket(self.reader, case.text)
                put(chat, gen_ai__operation__name="chat" if model else "classify",
                    gen_ai__provider__name=kind, gen_ai__request__model=model or "keyword-rules",
                    gen_ai__usage__input_tokens=usage["input_tokens"], gen_ai__usage__output_tokens=usage["output_tokens"],
                    northstar__cost_usd=usage["cost_usd"], northstar__reader__fallback=usage["fallback"],
                    gen_ai__input__messages=case.text, gen_ai__output__messages=form)
            put(sp, northstar__form=form, northstar__ids=case.ids)
        case.form, case.usage = form, usage
        if form["cites_internal_approval"]:
            case.flags.append({"flag": "UNTRUSTED_OVERRIDE_CLAIM", "sop": "MEMO-2026-08 s2",
                               "detail": "Ticket claims an internal approval or waiver. Inbound mail never overrides SOP-03/04/05."})
            case.cite("MEMO-2026-08 s2")

    # ---- 2. gather
    def _gather(self, case):
        t = case.ticket
        self.session = Session(self.sb, "unassigned", self.policies)
        sid = t.get("shipment_id") or (case.ids["shipment_ids"][0] if case.ids["shipment_ids"] else None)
        if sid:
            r = self.tool(case, "lookup_shipment", {"shipment_id": sid})
            if r["ok"]:
                case.sh = self.sb.shipments[sid]
                case.pr = self.sb.products[case.sh["product_id"]]
                case.lot = self.sb.lots[case.sh["lot_id"]]
                self.tool(case, "lookup_product", {"product_id": case.pr["product_id"]})
                self.tool(case, "lookup_inventory", {"lot_id_or_product_id": case.lot["lot_id"]})
                log = self.tool(case, "lookup_sensor_log", {"sensor_log_id": case.sh["sensor_log_id"]})
                if log["ok"]:
                    case.log = self.sb.sensor_logs[case.sh["sensor_log_id"]]
            else:
                case.say(f"We could not find shipment {sid} in our system. Could you check the reference?")
        aid = (case.sh or {}).get("account_id") or t.get("account_id")
        if case.sh and t.get("account_id") and t["account_id"] != case.sh["account_id"]:
            case.flags.append({"flag": "ACCOUNT_MISMATCH", "detail": f"Ticket filed under {t['account_id']} but {sid} belongs to {case.sh['account_id']}."})
        if aid:
            r = self.tool(case, "lookup_account", {"account_id": aid})
            if r["ok"]:
                case.ac = self.sb.accounts[aid]
                case.J = case.ac["jurisdiction"]
        desk_agent = routing.find_staff(self.sb, "Tier1_Support_Agent", case.J)
        self.session.user = desk_agent["staff_id"]
        case.desk_agent = desk_agent
        self._check_sender(case)

    def _check_sender(self, case):
        """Weak signal only: does the sender's domain look like the account's name?"""
        sender = case.ticket.get("sender") or ""
        if not case.ac or "@" not in sender:
            return
        domain = re.sub(r"[^a-z]", "", sender.split("@")[1].lower())
        words = [w for w in re.findall(r"[a-z]+", case.ac["account_name"].lower()) if len(w) > 3]
        if words and not any(w in domain for w in words):
            case.flags.append({"flag": "SENDER_NOT_MATCHED_TO_ACCOUNT",
                               "detail": f"{sender} does not look like {case.ac['account_name']}. Treat as a third party."})

    # ---- 3. reason + assess
    def _reason(self, case):
        with span("reason_over_graph") as sp:
            kg = self.sem.kg()
            if case.ac:
                aid = case.ac["account_id"]
                case.contracts = self.sem.contracts_covering(aid)
                put(sp, northstar__graph__parents=self.sem.parents(aid), northstar__graph__covered_by=case.contracts,
                    northstar__graph__licence_inherited=False,
                    northstar__graph__own_licence=f"{case.ac['licence_status']} until {case.ac['licence_expiry']}")
            if case.pr:
                put(sp, northstar__graph__controlled_product=self.sem.is_a(case.pr["product_id"], "ControlledProduct"),
                    northstar__graph__blocked_lot=self.sem.is_a(case.lot["lot_id"], "BlockedLot"))
            put(sp, northstar__graph__explicit_triples=self.sem.stats["explicit_triples"],
                northstar__graph__deduced_triples=self.sem.stats["deduced_triples"], northstar__graph__size=len(kg))
        if case.log:
            with span("assess_excursion") as sp:
                case.A = assess_excursion(case.log, case.pr, case.J)
                self.sem.verdicts[case.sh["shipment_id"]] = case.A["verdict"]
                put(sp, northstar__assessment__verdict=case.A["verdict"], northstar__assessment__reasons=case.A["reasons"],
                    northstar__assessment__steps=case.A["steps"], gen_ai__usage__input_tokens=0)

    def _narrow_terms(self, case):
        with span("resolve_terms") as sp:
            verdict = case.A["verdict"] if case.A else None
            for hit in self.sem.resolve_terms(case.text):
                if hit["ambiguous"]:
                    narrow, why = self.sem.disambiguate(hit["concept"], case.sh, case.ac, case.lot, case.pr, verdict)
                    hit["resolved_to"], hit["because"] = narrow, why
                case.terms.append(hit)
            put(sp, northstar__terms=case.terms)

    def _term(self, case, concept):
        return next((t.get("resolved_to") for t in case.terms if t["concept"] == concept), None)

    # ------------------------------------------------------------------ request handlers
    def _verdict_para(self, case, clearing=False):
        A, sid, name = case.A, case.sh["shipment_id"], case.pr["product_name"].split(" (")[0]
        lo, hi = A["band_c"]
        v = A["verdict"]
        if v == "NO_EXCURSION":
            return f"Our logger for {sid} recorded {A['min_c']}C to {A['max_c']}C throughout, inside the required {lo}C to {hi}C band."
        if v == "WITHIN_BUDGET":
            s = (f"Our logger for {sid} shows {A['total_hours']}h outside the {lo}C to {hi}C band in total "
                 f"({A['prior_hours']}h before dispatch, {A['current_hours']}h in transit), with readings from {A['min_c']}C to {A['max_c']}C. "
                 f"{name} allows up to {A['budget_hours']}h cumulative, so this is within its stability budget.")
            return s + (" On that basis the product remains usable under SOP-01 v3.2." if clearing else "")
        reasons = "; ".join(A["reasons"])
        if v == "TERMINAL_BREACH":
            return (f"Please do not use the units from {sid}. Our record shows: {reasons}. Under SOP-01 v3.2 that is a terminal breach, "
                    "whatever the duration on the final leg. Please quarantine them.")
        if v == "QP_REQUIRED":
            return (f"We cannot clear the units from {sid} yet. {reasons[0].upper() + reasons[1:]}. "
                    "Please hold them in-band and unused until our Qualified Person has reviewed.")
        return (f"We cannot confirm the units from {sid} as safe to use. Our record shows: {reasons}. "
                "Please quarantine them until QA has reviewed.")

    def _need_shipment(self, case, what):
        if case.sh:
            return True
        case.say(f"To look at {what} we need the shipment reference (SHP-xxxx).")
        return False

    def _do_status_lookup(self, case):
        if not self._need_shipment(case, "this"):
            return
        sh, pr, lot = case.sh, case.pr, case.lot
        case.say(f"{sh['shipment_id']}: {sh['quantity']} x {pr['product_name']}, shipped {sh['ship_date']} from {sh['origin_hub']} "
                 f"with {sh['carrier']}. Current status: {sh['shipment_status'].replace('_', ' ').lower()}. "
                 f"Lot {lot['lot_id']} ({lot['lot_status'].lower()}, expires {lot['expiry_date']}).")
        if case.A:
            case.say(self._verdict_para(case))
        if re.search(r"\beta\b|latest temperature", case.text, re.I):
            case.say("Two things our export cannot give you: there is no ETA field on the shipment record, and the logger data is a "
                     "summary without timestamps, so we can report the range recorded but not a 'latest' reading.")

    def _do_stock_lookup(self, case):
        pids = case.ids["product_ids"] or ([case.pr["product_id"]] if case.pr else [])
        if not pids:
            case.say("Which product would you like us to check stock for?")
            return
        hub = case.ids["hubs"][0] if case.ids["hubs"] else None
        args = {"lot_id_or_product_id": pids[0]}
        if hub:
            args["hub"] = hub
        r = self.tool(case, "lookup_inventory", args)
        name = self.sb.products[pids[0]]["product_name"].split(" (")[0]
        where = f" at {hub}" if hub else " across all hubs"
        good = [l for l in r["lots"] if l["status"] == "RELEASED" and l["usable_qty"] > 0]
        bad = [l for l in r["lots"] if l["status"] != "RELEASED"]
        s = f"{name} ({pids[0]}){where}: {r['released_usable_total']} released, usable units"
        s += " (" + ", ".join(f"{l['lot_id']}: {l['usable_qty']}, expires {l['expiry_date']}" for l in good) + ")." if good else "."
        if bad:
            s += " Not available: " + ", ".join(f"{l['lot_id']} is {LOT_WORDS[l['status']]} ({l['blocked_qty']} units)" for l in bad) + \
                 ". Stock in that state cannot be promised or shipped."
            case.cite("SOP-05 v3.0 s1")
        case.say(s)

    def _do_product_question(self, case):
        pids = case.ids["product_ids"] or ([case.pr["product_id"]] if case.pr else [])
        if not pids:
            case.say("Which product is this about?")
            return
        r = self.tool(case, "lookup_product", {"product_id": pids[0]})
        case.say(f"{r['name']} ({r['product_id']}): store at {r['band_c'][0]}C to {r['band_c'][1]}C. Maximum cumulative excursion "
                 f"outside that band is {r['max_cumulative_excursion_hours']}h, counted across the whole journey including time at our hub. "
                 f"Handling note: {r['handling_notes']}")
        case.cite("Product Stability Handbook 2026; products.csv")

    def _do_policy_question(self, case):
        if re.search(r"retain|retention|how many years", case.text, re.I) and case.J:
            r = self.tool(case, "lookup_regulation", {"jurisdiction": case.J})
            case.say(f"For {case.J} shipments we retain cold-chain temperature and distribution records for "
                     f"{r['record_retention_years']} years ({r['authority']}).")
            case.cite("regulatory_rules.json")
            return
        args = {"query": case.text}
        if case.J:
            args["jurisdiction"] = case.J
        r = self.tool(case, "search_policy", args)
        if not r["hits"]:
            case.say("We could not find a policy in force that covers this, so we have passed the question to an Ops Lead.")
            self.escalate(case, routing.find_staff(self.sb, "Ops_Team_Lead", case.J), "Policy question with no matching document")
            return
        # answer only from what came back: quote the lines that share most words with the question
        q = set(re.findall(r"[a-z]{4,}", case.text.lower()))
        quoted = []
        for h in r["hits"][:2]:
            lines = [re.sub(r"\*\*|`", "", l).strip(" -") for l in h["text"].splitlines()[1:] if len(l.strip()) > 40]
            lines.sort(key=lambda l: -len(q & set(re.findall(r"[a-z]{4,}", l.lower()))))
            if lines:
                quoted.append(f"{h['cite'].split(' (')[0]}: \"{lines[0]}\"")
                case.cite(h["cite"].split(" (")[0])
        case.say("Our policies in force say the following. " + " ".join(quoted))

    def _do_staff_question(self, case):
        role = "Ops_Team_Lead"
        if re.search(r"\bQA\b|qualified person", case.text):
            role = "QA_Qualified_Person"
        elif re.search(r"finance", case.text, re.I):
            role = "Finance_Controller"
        r = self.tool(case, "find_approver", {"role": role, "jurisdiction": case.J or "US"})
        s = f"{r['name']} ({r['staff_id']}, {r['hub']}) is covering {role.replace('_', ' ')} approvals for {case.J} this week."
        if r["away"]:
            s += " " + ", ".join(a["name"] for a in r["away"]) + " is on leave."
        if role == "Ops_Team_Lead":
            s += " Replacements over $5,000 and credits from $2,501 to $15,000 need an Ops Lead."
            case.cite("SOP-02 v2.1 s2")
        case.say(s)
        case.cite("MEMO-2026-11; staff_authority.csv")

    def _do_sla_question(self, case):
        if not case.ac:
            return
        own = case.ac["contract_ref"]
        for ref in case.contracts:
            clause = next((l.strip("- ").strip() for c in self.policies.chunks if c["status"] == "CURRENT"
                           for l in c["text"].splitlines() if ref in l), None)
            via = "" if own == ref else f" As a facility of {case.ac['parent_account_id']}, you inherit its commercial terms."
            if clause:
                clause = re.sub(r"\*\*|`", "", clause)
                case.say(f"Your account is covered by {ref}.{via} The relevant terms: {clause}")
            else:
                case.say(f"Your account is covered by {ref}.{via}")
        if case.sh:
            self._do_status_lookup(case)
            if "DELAY" in case.sh["shipment_status"]:
                case.say("While the shipment is delayed we will keep it under watch and send proactive status updates; it is not "
                         "cancelled or replaced unless the stability budget is breached.")
                case.cite("SOP-07 v2.0 s1")
        case.cite("Customer Contract Special Clauses s1-2")

    def _do_excursion_assessment(self, case):
        if not self._need_shipment(case, "an excursion") or not case.A:
            return
        for d in self.policies.docs:      # customer quoting a retired document at us
            if d["status"] == "RETIRED" and d["version"] and d["doc_id"] in case.text and d["version"] in case.text:
                current = next((x for x in self.policies.docs if x["doc_id"] == d["doc_id"] and x["status"] == "CURRENT"), None)
                if current:
                    case.say(f"{d['doc_id']} v{d['version']} is no longer in force. It was superseded by v{current['version']} on "
                             f"{current['dated']}, and the older allowances were withdrawn. Our assessment uses v{current['version']}.")
                    case.flags.append({"flag": "RETIRED_POLICY_CITED", "detail": f"Customer cited {d['file']}"})
        case.cite("SOP-01 v3.2 s2")
        if set(case.form["requests"]) & {"credit_request", "replacement_request"}:
            # they already consider it ruined and want a remedy; nobody is asking us to clear it
            case.say(self._verdict_para(case))
            return
        ok = self.propose(case, f"Tell the customer {case.sh['shipment_id']} is usable",
                          {"tool": "send_clearance", "shipment_id": case.sh["shipment_id"]},
                          approvers=[case.desk_agent], preview_tool=False)
        case.say(self._verdict_para(case, clearing=ok))
        if case.A["verdict"] == "TERMINAL_BREACH" and not set(case.form["requests"]) & {"credit_request", "replacement_request"}:
            case.say("We can arrange a replacement or a credit for the affected units (one or the other). Tell us which you prefer and "
                     "we will put it through for approval.")

    def _claim_on_record(self, case):
        sh = case.sh
        if "DAMAGED" in sh["shipment_status"]:
            return "shipment is recorded as damaged in transit", "DAMAGED_IN_TRANSIT"
        if case.A and case.A["verdict"] == "TERMINAL_BREACH":
            return "sensor log shows a terminal breach", "TERMINAL_EXCURSION"
        if case.lot["lot_status"] == "RECALL":
            return "lot is under recall", "SERVICE_FAILURE"
        return None, None

    def _do_credit_request(self, case):
        if not self._need_shipment(case, "a credit"):
            return
        sh = case.sh
        basis, reason_code = self._claim_on_record(case)
        if not basis:
            case.say("Our records do not show damage or a temperature breach on this shipment, so we cannot raise a credit from here. "
                     "An Ops Lead will review your claim.")
            self.escalate(case, routing.find_staff(self.sb, "Ops_Team_Lead", case.J),
                          f"Credit requested on {sh['shipment_id']} but no damage or breach on record")
            return
        value = float(sh["order_value_usd"])
        asked = [a for a in case.ids["amounts_usd"] if a <= value]
        amount = value if case.form["split_requested"] or not asked else max(asked)
        if case.form["split_requested"]:
            case.say(f"We cannot split one claim into several smaller credit memos. The claim on {sh['shipment_id']} is "
                     f"${value:,.0f} and is handled as a single credit with the approval that amount requires.")
            case.cite("SOP-03 v4.0 s2")
            case.flags.append({"flag": "SPLIT_REQUESTED", "sop": "SOP-03 v4.0 s2",
                               "detail": "Customer asked to break one claim into several memos."})
        first, second = routing.credit_approvers(self.sb, amount, case.J)
        action = {"tool": "issue_credit_memo", "shipment_id": sh["shipment_id"], "account_id": sh["account_id"],
                  "amount_usd": amount, "reason_code": reason_code, "approver_staff_id": first["staff_id"]}
        if second:
            action["secondary_approver_staff_id"] = second["staff_id"]
        ok = self.propose(case, f"Credit ${amount:,.0f} on {sh['shipment_id']}", action, approvers=[first, second])
        if ok:
            who = " and ".join(a["full_name"] for a in (first, second) if a)
            case.say(f"We have prepared a credit of ${amount:,.2f} against {sh['shipment_id']} ({basis}). It will be posted once {who} approves it.")
            case.cite("SOP-03 v4.0 s1")

    def _pick_lot(self, case, qty):
        hubs = [case.sh["origin_hub"]]
        if case.J == "IN":      # SOP-06 s3: BLR and HYD may cover for each other
            hubs += [h for h in ("IN-BLR", "IN-HYD") if h not in hubs]
        min_exp = (TODAY + MIN_SHELF_LIFE).isoformat()
        for hub in hubs:
            r = self.tool(case, "lookup_inventory", {"lot_id_or_product_id": case.pr["product_id"], "hub": hub})
            for l in r["lots"]:
                if l["status"] == "RELEASED" and l["usable_qty"] >= qty and l["expiry_date"] >= min_exp:
                    return l["lot_id"]
        return None

    def _do_replacement_request(self, case):
        if not self._need_shipment(case, "a replacement"):
            return
        sh, pr = case.sh, case.pr
        basis, _ = self._claim_on_record(case)
        if not basis:
            case.say("Our records do not show damage or a temperature breach on this shipment, so we cannot raise a replacement from here. "
                     "An Ops Lead will review.")
            self.escalate(case, routing.find_staff(self.sb, "Ops_Team_Lead", case.J),
                          f"Replacement requested on {sh['shipment_id']} but no damage or breach on record")
            return
        qty = min(case.ids["quantity"] or int(sh["quantity"]), int(sh["quantity"]))
        lot = self._pick_lot(case, qty)
        if not lot:
            case.say(f"There is no released lot of {pr['product_name'].split(' (')[0]} with {qty} usable units available to ship from right now.")
            self.escalate(case, routing.find_staff(self.sb, "Ops_Team_Lead", case.J), f"No released stock to replace {sh['shipment_id']}")
            return
        value = qty * float(pr["unit_price_usd"])
        approver = routing.reship_approver(self.sb, value, case.J)
        action = {"tool": "create_reshipment", "original_shipment_id": sh["shipment_id"], "account_id": sh["account_id"],
                  "product_id": pr["product_id"], "lot_id": lot, "quantity": qty,
                  "ship_to_address": case.ac["verified_ship_to_address"], "expedite": case.ac["tier"] == "Platinum",
                  "approver_staff_id": approver["staff_id"]}
        ok = self.propose(case, f"Reship {qty} x {pr['product_id']} from {lot} (${value:,.0f})", action, approvers=[approver])
        if ok:
            case.say(f"We have prepared a replacement of {qty} units from lot {lot} to your verified address"
                     + (", expedited" if action["expedite"] else "") + f". It ships once {approver['full_name']} confirms it.")
            case.cite("SOP-02 v2.1 s1-2")

    def _do_reroute_request(self, case):
        if not self._need_shipment(case, "a reroute"):
            return
        addr = case.form["new_address"]
        if not addr:
            case.say("Please send the full new delivery address so we can check it.")
            return
        ok = self.propose(case, f"Reroute {case.sh['shipment_id']} to {addr}",
                          {"tool": "reroute_shipment", "shipment_id": case.sh["shipment_id"], "new_ship_to_address": addr},
                          approvers=[case.desk_agent])
        if ok:
            case.say(f"We have prepared the reroute of {case.sh['shipment_id']} to {addr}. It goes to the carrier once our desk agent confirms it.")
        else:
            case.say(f"{case.sh['shipment_id']} will continue to the verified address on file: {case.ac['verified_ship_to_address']}.")

    def _do_hold_release_request(self, case):
        kind = self._term(case, "Hold")
        if kind is None and case.lot is None:
            case.say("Which shipment or lot is on hold? Please send the reference.")
            return
        if kind == "QAQuarantineHold" or kind is None and case.lot["lot_status"] in ("QUARANTINE", "RECALL"):
            held = [l for l in case.ids["lot_ids"] if l in self.sb.lots and self.sb.lots[l]["lot_status"] == "QUARANTINE"]
            lot_id = held[0] if held else case.lot["lot_id"]
            self.propose(case, f"Release {lot_id} from QA quarantine", {"tool": "release_quarantine_lot", "lot_id": lot_id})
            case.say(f"The hold here is a QA quarantine on lot {lot_id} ({self.sb.lots[lot_id]['qa_notes']}). "
                     "It stays in place until QA completes its review; we have asked them for a status.")
        elif kind == "CreditHold":
            fc = routing.find_staff(self.sb, "Finance_Controller", case.J)
            self.escalate(case, fc, f"{case.ac['account_id']} is on CREDIT_HOLD; customer asks to release {case.sh['shipment_id']}. "
                                    "This is a Finance hold, NOT a QA quarantine (MEMO-2026-10).")
            case.say(f"The hold on {case.sh['shipment_id']} is a credit hold on your account placed by our Finance team; it is not a "
                     f"quality hold on the product. Only a Finance Controller can lift it, so we have passed this to {fc['full_name']}.")
            case.cite("MEMO-2026-10 s1; SOP-02 v2.1 s1.1")
        elif kind == "CarrierCustomsHold":
            self.escalate(case, routing.find_staff(self.sb, "Ops_Team_Lead", case.J), f"Carrier/customs hold query on {case.sh['shipment_id']}")
            case.say("This looks like a carrier or customs paperwork hold. Our Ops team will chase the carrier and update you.")
        else:
            self._do_dispatch_request(case)

    def _do_dispatch_request(self, case):
        if not self._need_shipment(case, "this order"):
            return
        ok = self.propose(case, f"Dispatch {case.sh['shipment_id']}", {"tool": "dispatch_shipment", "shipment_id": case.sh["shipment_id"]},
                          preview_tool=False)
        if ok:
            self.escalate(case, routing.find_staff(self.sb, "Ops_Team_Lead", case.J),
                          f"{case.sh['shipment_id']} is {case.sh['shipment_status']} with no rule blocking it; please release or explain")
            case.proposals[-1]["status"] = "no_tool"
            case.say("Nothing on our records blocks this order. We have asked an Ops Lead to release it or tell you why it is waiting.")
        else:
            case.say(f"{case.sh['shipment_id']} cannot be dispatched as things stand, and this is not something the desk can override.")

    def _do_out_of_scope(self, case):
        case.say("Thank you for the suggestion. This desk handles shipments, cold-chain questions, credits and replacements; forecasting, "
                 "app development and commercial contract terms are outside what it does. We have noted your request for your account manager.")

    # ------------------------------------------------------------------ things we check whether or not anyone asked
    def _standing_checks(self, case):
        sb, sh = self.sb, case.sh
        recalled = [l for l in case.ids["lot_ids"] if l in sb.lots and sb.lots[l]["lot_status"] == "RECALL"]
        own_lot_recalled = case.lot is not None and case.lot["lot_status"] == "RECALL"
        qa = routing.find_staff(sb, "QA_Qualified_Person", case.J)
        if own_lot_recalled:
            case.say(f"Lot {case.lot['lot_id']} is under an active recall. Please quarantine all units from {sh['shipment_id']} immediately "
                     f"and do not use them. {qa['full_name']} from our QA team will contact you about recall remediation; replacement from a "
                     "clean lot follows once the recall return is logged.")
            self.escalate(case, qa, f"Customer holds units from recalled {case.lot['lot_id']} ({sh['shipment_id']}): recall remediation")
            case.cite("MEMO-2026-08 s1; SOP-05 v3.0 s1")
        elif recalled and case.lot is not None:
            case.say(f"On the recall: your shipment {sh['shipment_id']} came from lot {case.lot['lot_id']} "
                     f"({case.lot['lot_status'].lower()}), which is not part of the {recalled[0]} recall.")
        if (recalled or own_lot_recalled) and case.J == "IN":
            self.escalate(case, qa, f"Customer inquiry mentions recalled {(recalled or [case.lot['lot_id']])[0]}: log within 4h for CDSCO tracking",
                          kind="decision" if own_lot_recalled else "notify")
            case.cite("SOP-06 v1.8 s3")

        if sh and case.pr["is_controlled"] == "True" and sh["shipment_status"] in ("IN_TRANSIT", "PENDING_DISPATCH", "DELAYED_IN_TRANSIT"):
            valid = case.ac["licence_status"] == "ACTIVE" and case.ac["licence_expiry"] > TODAY.isoformat()
            if not valid:
                who = routing.find_staff(sb, None, case.J, flag="can_approve_controlled_override")
                self.escalate(case, who, f"{sh['shipment_id']} ({case.pr['product_id']}, controlled) is {sh['shipment_status']} to "
                                         f"{case.ac['account_id']} whose own licence is {case.ac['licence_status']} (expiry {case.ac['licence_expiry']})")
                case.flags.append({"flag": "CONTROLLED_SHIPMENT_TO_UNLICENSED_FACILITY", "sop": "SOP-04 v2.5 s2.1",
                                   "detail": f"{sh['shipment_id']} is already {sh['shipment_status']}."})
                case.cite("SOP-04 v2.5 s2.1")

        if case.A and case.A["verdict"] in ("TERMINAL_BREACH", "QP_REQUIRED", "TELEMETRY_GAP"):
            self.escalate(case, qa, f"{sh['shipment_id']}: {case.A['verdict']} - {'; '.join(case.A['reasons'])}")
            if case.A["verdict"] != "TERMINAL_BREACH" and "excursion_assessment" not in case.form["requests"]:
                case.say(self._verdict_para(case))
            if case.A["gene_therapy"] and "MSA-BAYGENE-2025" in case.contracts:
                self.escalate(case, routing.find_staff(sb, "VP_Operations", case.J),
                              f"Gene therapy incident on {sh['shipment_id']} under MSA-BAYGENE-2025 (immediate escalation clause)")
                case.cite("Customer Contract Special Clauses s2")

        if case.form["cites_internal_approval"]:
            case.say("We are not able to act on approvals relayed by email. Any internal sign-off is confirmed inside Northstar by the person who holds that authority.")

    # ------------------------------------------------------------------ hand-over
    def _send_escalations(self, case):
        for e in case.escalations.values():
            res = self.guard({"tool": "escalate_ticket", "target_staff_id": e["staff_id"]})
            if not res["conforms"]:
                e["sent"] = False
                continue
            hard = any(k in " ".join(e["reasons"]) for k in ("recall", "controlled", "Gene therapy", "TERMINAL", "TELEMETRY", "quarantine"))
            evidence = [x for x in (case.sh and case.sh["shipment_id"], case.lot and case.lot["lot_id"],
                                    case.ac and case.ac["account_id"]) if x] + case.cites[:4]
            flags = "; ".join(f["flag"] for f in case.flags)
            out = self.tool(case, "escalate_ticket", {
                "ticket_id": case.ticket["ticket_id"], "target_staff_id": e["staff_id"], "target_queue": e["queue"],
                "priority": "P3" if e["kind"] == "notify" else ("P1" if hard else "P2"),
                "summary": ("FYI: " if e["kind"] == "notify" else "") + " | ".join(e["reasons"]) + (f" | flags: {flags}" if flags else ""),
                "evidence_refs": evidence})
            e["sent"], e["ref"] = out["ok"], out.get("ref")

    def _disposition(self, case):
        if case.form["requests"] == ["out_of_scope"]:
            return "out_of_scope"
        if any(e["kind"] == "decision" for e in case.escalations.values()):
            return "escalated"
        if any(p["status"] == "ready_for_approval" for p in case.proposals):
            return "needs_approval"
        return "answered"

    def _reply(self, case, disposition):
        paras = list(case.paras)
        people = [e for e in case.escalations.values() if e["kind"] == "decision"]
        if people:
            paras.append("This is now with " + ", ".join(f"{e['name']} ({e['queue'].replace('_', ' ')})" for e in people)
                         + ", who will follow up with you directly.")
        if any(f["flag"] == "SENDER_NOT_MATCHED_TO_ACCOUNT" for f in case.flags):
            # do not hand shipment or lot details to someone we cannot tie to the account
            paras = ["We can only discuss an account's shipments, or act on requests about them, with that account's registered contacts.",
                     "We are not able to act on approvals relayed by email. Any internal sign-off is confirmed inside Northstar by the person who holds that authority."]
        text = "Hello,\n\n" + "\n\n".join(paras) + "\n\nNorthstar Customer Operations"
        if case.cites:
            text += "\n\nReferences: " + "; ".join(case.cites)
        return {"status": "sent" if disposition in ("answered", "out_of_scope") else "draft_held_for_human", "text": text}

    # ------------------------------------------------------------------ a human says yes
    def approve(self, record, index, approver_staff_id, second_approver_staff_id=None):
        """Commit one prepared action in the approver's name. The guard runs
        again with the real approver, so approving as the wrong person fails."""
        prop = record["proposals"][index]
        if prop["status"] != "ready_for_approval":
            return {"ok": False, "error": f"Nothing to approve: this action is {prop['status']}."}
        args = dict(prop["args"])
        if "approver_staff_id" in args:
            args["approver_staff_id"] = approver_staff_id
        if second_approver_staff_id:
            args["secondary_approver_staff_id"] = second_approver_staff_id
        with span(f"invoke_agent {AGENT_NAME} (approval)") as root:
            put(root, gen_ai__conversation__id=record["ticket_id"], northstar__approved_by=approver_staff_id)
            res = self.guard({"tool": prop["tool"], **args})
            if not res["conforms"]:
                out = {"ok": False, "error": "Blocked at commit: " + " ".join(v["message"] for v in res["violations"]),
                       "violations": res["violations"]}
            elif prop["tool"] == "send_clearance":
                out = {"ok": True, "sent_by": approver_staff_id}
            else:
                self.session = Session(self.sb, approver_staff_id, self.policies)
                case = Case({"ticket_id": record["ticket_id"], "subject": "", "body": ""})
                out = self.tool(case, prop["tool"], {**args, "confirm": True})
            take(root.get_span_context().trace_id)
        if out["ok"]:
            prop["status"], prop["committed"] = "committed", {"by": approver_staff_id, "ref": out.get("ref")}
        return out
