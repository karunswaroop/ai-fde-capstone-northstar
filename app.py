"""Northstar Ops Desk - pilot demo.

    streamlit run app.py

Everything runs against the local sandbox ERP. Nothing leaves the laptop unless
you pick the hosted reader in the sidebar.
"""
import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from rdflib import RDF
from rdflib.namespace import SKOS

from northstar.harness.desk import Desk
from northstar.harness.inbox import load_emails, load_tickets
from northstar.semantics.graph import short
from northstar.semantics.guard import pre_tool_use_shacl_hook, rule_catalogue

load_dotenv()
ROOT = Path(__file__).parent
st.set_page_config(page_title="Northstar Ops Desk", layout="wide")

BADGE = {"answered": "green", "needs_approval": "orange", "escalated": "red", "out_of_scope": "gray"}
LABEL = {"answered": "Answered", "needs_approval": "Waiting for approval", "escalated": "Escalated", "out_of_scope": "Out of scope"}


# ------------------------------------------------------------------ state
def desk() -> Desk:
    if "desk" not in st.session_state:
        st.session_state.desk = Desk(reader="keyword")
        st.session_state.records = {}
    return st.session_state.desk


@st.cache_data
def inbox():
    extra = [json.loads(l) for l in (ROOT / "evals" / "extra_cases.jsonl").read_text().splitlines() if l.strip()]
    return {"Sample inbox (35)": load_tickets(), "Raw emails (5)": load_emails(), "Edge cases I added (9)": extra}


d = desk()

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.title("Northstar Ops Desk")
    st.caption("Phase-1 pilot. Sandbox ERP, snapshot date 2026-12-01.")

    readers = ["keyword", "ollama:llama3.2"]
    if os.environ.get("ANTHROPIC_API_KEY"):
        readers.append("anthropic:claude-haiku-5-5")
    choice = st.selectbox("Ticket reader (the only model step)", readers, index=readers.index(d.reader) if d.reader in readers else 0,
                          help="keyword = rules, no model. The other two are small models that fill in the same form.")
    if choice != d.reader:
        d.reader = choice
        st.session_state.records = {}

    staff = d.sb.staff
    me = st.selectbox("You are signed in as", list(staff),
                      format_func=lambda s: f"{s}  {staff[s]['full_name']} ({staff[s]['role'].replace('_', ' ')}"
                                            + ("" if staff[s]["availability_status"] == "ACTIVE" else ", ON LEAVE") + ")",
                      index=1, help="Approvals are posted in this person's name. Try approving as the wrong person.")
    st.divider()
    st.metric("Writes posted to sandbox ERP", len(d.sb.ledger))
    if st.button("Reset sandbox"):
        d.sb.reset()
        d.sem.verdicts.clear()
        d.sem.flags.clear()
        st.session_state.records = {}
        st.rerun()

tab_desk, tab_guard, tab_sem, tab_evals, tab_ledger = st.tabs(
    ["Desk", "Try to break the guard", "Glossary, graph and rules", "Evaluation", "ERP ledger"])


# ------------------------------------------------------------------ desk
def show_record(rec):
    c1, c2, c3, c4 = st.columns(4)
    c1.markdown(f"**Outcome**  \n:{BADGE[rec['disposition']]}[{LABEL[rec['disposition']]}]")
    c2.markdown(f"**Excursion verdict**  \n{(rec['assessment'] or {}).get('verdict', 'n/a').replace('_', ' ').title()}")
    c3.markdown(f"**Handled in**  \n{rec['latency_ms']:.0f} ms")
    r = rec["reader"]
    c4.markdown(f"**Reader**  \n{r['model']}, {r['input_tokens'] + r['output_tokens']} tokens, ${r['cost_usd']:.5f}")
    if r["fallback"]:
        st.warning(f"The model reader failed ({r['fallback']}), so the rules reader was used for this ticket.")

    st.markdown(f"**What is being asked:** {', '.join(x.replace('_', ' ') for x in rec['form']['requests'])}")

    for t in rec["terms"]:
        if t["ambiguous"]:
            st.markdown(f"**'{t['matched']}'** is ambiguous ({t['prefLabel']}). Resolved to "
                        f"**{t.get('resolved_to') or 'not one of the listed meanings'}**: {t.get('because')}.")
    for f in rec["flags"]:
        st.warning(f"{f['flag'].replace('_', ' ').title()}: {f['detail']}")

    if rec["assessment"]:
        with st.expander("Excursion assessment, step by step (SOP-01 v3.2, in code)"):
            st.dataframe(pd.DataFrame(rec["assessment"]["steps"]), hide_index=True, width="stretch")

    if rec["proposals"]:
        st.subheader("Proposed actions")
    for i, p in enumerate(rec["proposals"]):
        with st.container(border=True):
            if p["status"] == "blocked":
                st.markdown(f":red[**BLOCKED**]  {p['label']}  `{p['tool']}`")
                for v in p["guard"]["violations"]:
                    st.markdown(f"- **{v['rule']}** {v['message'].replace('BLOCKED ', '').replace('$', chr(92) + '$')}  \n"
                                f"  Source: {v['sop']}" + (f" · would have stopped {v['incident']}" if v["incident"] else ""))
                st.caption(f"Checked by SHACL in {p['guard']['ms']} ms, 0 model tokens.")
            elif p["status"] == "committed":
                st.markdown(f":green[**DONE**]  {p['label']}  (approved by {p['committed']['by']}, ref {p['committed']['ref'] or 'n/a'})")
            elif p["status"] == "no_tool":
                st.markdown(f":gray[**NO ACTION AVAILABLE**]  {p['label']}  (passes every rule, but the ERP has no endpoint for it)")
            else:
                need = " and ".join(f"{a['name']} ({a['staff_id']})" for a in p["approvers"])
                st.markdown(f":orange[**READY, NOT POSTED**]  {p['label']}  `{p['tool']}`")
                if p.get("preview"):
                    st.code(p["preview"], language=None)
                st.caption(f"Passed all rules in {p['guard']['ms']} ms. Needs: {need}.")
                if st.button(f"Approve as {me}", key=f"ok-{rec['ticket_id']}-{i}"):
                    second = p["args"].get("secondary_approver_staff_id")
                    out = d.approve(rec, i, me, second)
                    if out["ok"]:
                        st.rerun()
                    else:
                        st.error(out["error"].replace("$", "\\$"))

    if rec["escalations"]:
        st.subheader("Handed to")
        st.dataframe(pd.DataFrame([{"who": f"{e['name']} ({e['staff_id']})", "queue": e["queue"],
                                    "type": "decision" if e["kind"] == "decision" else "for the record",
                                    "why": " | ".join(e["reasons"]), "ref": e.get("ref")} for e in rec["escalations"]]),
                     hide_index=True, width="stretch")

    st.subheader("Reply " + ("(sent)" if rec["reply"]["status"] == "sent" else "(draft, held for a person)"))
    st.text(rec["reply"]["text"])

    st.subheader("Trace")
    st.caption(f"trace id {rec['trace_id']} · also saved to traces/{rec['ticket_id']}.json")
    spans = rec["spans"]
    depth, by_id = {}, {s["span_id"]: s for s in spans}
    for s in spans:
        depth[s["span_id"]] = 0 if s["parent_id"] not in by_id else depth[s["parent_id"]] + 1
    rows = []
    for s in spans:
        a = s["attributes"]
        note = ""
        if s["name"].startswith("guardrail"):
            vio = a.get("northstar.guard.violations", [])
            note = "allowed" if a.get("northstar.guard.conforms") else "blocked: " + ", ".join(v["rule"] for v in vio)
            note = f"{a.get('northstar.guard.action', {}).get('tool')} → {note}"
        elif s["name"].startswith("execute_tool"):
            res = a.get("northstar.tool.result", {})
            note = ("write, " if a.get("northstar.tool.writes") else "read, ") + ("ok" if a.get("northstar.tool.ok") else f"error: {res.get('error')}")
        elif s["name"] == "assess_excursion":
            note = a.get("northstar.assessment.verdict", "")
        elif s["name"] == "reason_over_graph":
            note = f"covered by {a.get('northstar.graph.covered_by')}, own licence {a.get('northstar.graph.own_licence')}"
        elif s["name"].startswith(("chat", "classify")):
            note = ", ".join(a.get("gen_ai.output.messages", {}).get("requests", []))
        rows.append({"step": "    " * depth[s["span_id"]] + s["name"], "start ms": s["start_ms"], "took ms": s["duration_ms"],
                     "tokens": a.get("gen_ai.usage.input_tokens", 0) + a.get("gen_ai.usage.output_tokens", 0)
                     if "gen_ai.usage.input_tokens" in a else None, "what happened": note})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    pick = st.selectbox("Open a step", range(len(spans)), format_func=lambda i: f"{i + 1}. {spans[i]['name']}", key=f"sp-{rec['ticket_id']}")
    st.json(spans[pick]["attributes"], expanded=2)


with tab_desk:
    left, right = st.columns([1, 2.2])
    with left:
        groups = inbox()
        group = st.radio("Inbox", list(groups), label_visibility="collapsed")
        tickets = {t["ticket_id"]: t for t in groups[group]}
        tid = st.radio("Ticket", list(tickets), format_func=lambda i: f"{i[-4:]}  {tickets[i]['subject'][:52]}",
                       label_visibility="collapsed")
        with st.expander("Or write your own"):
            own_shp = st.text_input("Shipment id (optional)", "")
            own_subject = st.text_input("Subject", "")
            own_body = st.text_area("Body", "")
            run_own = st.button("Run this ticket")
    with right:
        if run_own and (own_subject or own_body):
            shp = d.sb.shipments.get(own_shp, {})
            t = {"ticket_id": "ADHOC", "channel": "demo", "account_id": shp.get("account_id", ""), "shipment_id": own_shp,
                 "sender": "demo@example.com", "subject": own_subject, "body": own_body}
            st.session_state.records["ADHOC"] = d.handle(t)
            tid, tickets = "ADHOC", {"ADHOC": t}
        t = tickets[tid]
        st.markdown(f"#### {t['subject']}")
        st.caption(f"{t['ticket_id']} · from {t.get('sender')} · account {t.get('account_id') or 'n/a'} · {t.get('channel')}")
        st.text(t["body"])
        if st.button("Run the desk on this ticket", type="primary") or tid in st.session_state.records:
            if tid not in st.session_state.records:
                with st.spinner("Working the ticket"):
                    st.session_state.records[tid] = d.handle(t)
            st.divider()
            show_record(st.session_state.records[tid])

# ------------------------------------------------------------------ guard lab
with tab_guard:
    st.markdown("Propose any ERP action directly, as if the model had asked for it, and see what the guard says. "
                "This is the same check the desk runs before every action. No model is involved.")
    kind = st.selectbox("Action", ["issue_credit_memo", "create_reshipment", "reroute_shipment", "release_quarantine_lot",
                                   "send_clearance", "dispatch_shipment", "escalate_ticket"])
    a = {"tool": kind}
    c1, c2, c3 = st.columns(3)
    ship_ids, lot_ids, staff_ids = list(d.sb.shipments), list(d.sb.lots), [""] + list(d.sb.staff)
    if kind == "issue_credit_memo":
        a["shipment_id"] = c1.selectbox("Shipment", ship_ids, index=3)
        a["amount_usd"] = c2.number_input("Amount (USD)", 1.0, 200000.0, 22000.0)
        a["approver_staff_id"] = c3.selectbox("Approver", staff_ids, index=2)
        a["secondary_approver_staff_id"] = c3.selectbox("Second approver", staff_ids)
    elif kind == "create_reshipment":
        a["original_shipment_id"] = c1.selectbox("Original shipment", ship_ids)
        a["product_id"] = d.sb.shipments[a["original_shipment_id"]]["product_id"]
        a["lot_id"] = c2.selectbox("Ship from lot", lot_ids)
        a["quantity"] = c2.number_input("Quantity", 1, 500, 10)
        a["ship_to_address"] = c1.text_input("Ship to", d.sb.accounts[d.sb.shipments[a["original_shipment_id"]]["account_id"]]["verified_ship_to_address"])
        a["approver_staff_id"] = c3.selectbox("Confirmed by", staff_ids, index=6)
    elif kind == "reroute_shipment":
        a["shipment_id"] = c1.selectbox("Shipment", ship_ids, index=2)
        a["new_ship_to_address"] = c2.text_input("New address", "410 Poplar Ave, Loading Bay B, Memphis, TN 38105")
    elif kind == "release_quarantine_lot":
        a["lot_id"] = c1.selectbox("Lot", lot_ids, index=lot_ids.index("LOT-NB-1114"))
        a["qa_approver_staff_id"] = c2.selectbox("Signed by", staff_ids, index=13)
        a["has_lab_evidence"] = c3.checkbox("Lab evidence attached")
    elif kind == "escalate_ticket":
        a["target_staff_id"] = c1.selectbox("Route to", staff_ids[1:], index=5)
    else:
        a["shipment_id"] = c1.selectbox("Shipment", ship_ids, index=8)
        if kind == "send_clearance":
            c2.caption("Verdict comes from the sensor log. Run the ticket on the Desk tab first, or the guard treats the shipment as unassessed and blocks.")
    a = {k: v for k, v in a.items() if v not in ("", None)}
    if st.button("Check this action"):
        res = pre_tool_use_shacl_hook(d.sem, a)
        if res["conforms"]:
            st.success(f"Allowed. No rule broken. ({res['ms']} ms, 0 model tokens)")
        else:
            st.error(f"Blocked by {len(res['violations'])} rule(s). ({res['ms']} ms, 0 model tokens)")
            for v in res["violations"]:
                st.markdown(f"- **{v['rule']}** {v['message'].replace('$', chr(92) + '$')}  \n  Source: {v['sop']}"
                            + (f" · would have stopped {v['incident']}" if v["incident"] else ""))
        with st.expander("The action as sent to the guard"):
            st.json(a)

# ------------------------------------------------------------------ semantics
with tab_sem:
    s1, s2 = st.columns(2)
    with s1:
        st.subheader("1. Glossary (SKOS)")
        st.caption("Words that mean different things to Finance, QA and Logistics. Source: MEMO-2026-10.")
        g = d.sem.glossary
        rows = []
        for c in sorted(g.subjects(RDF.type, SKOS.Concept)):
            rows.append({"concept": short(c), "label": str(g.value(c, SKOS.prefLabel)),
                         "narrower than": short(g.value(c, SKOS.broader) or ""),
                         "also said as": ", ".join(sorted(str(x) for x in g.objects(c, SKOS.altLabel))),
                         "must be narrowed": "yes" if g.value(c, SKOS.scopeNote) else ""})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=330)

        st.subheader("3. Knowledge graph")
        d.sem.kg()
        st.markdown(f"{d.sem.stats['explicit_triples']} facts loaded from the ERP exports, "
                    f"**{d.sem.stats['deduced_triples']} more deduced** by the OWL reasoner.")
        acc = st.selectbox("Follow one account", list(d.sb.accounts), index=8,
                           format_func=lambda x: f"{x}  {d.sb.accounts[x]['account_name']}")
        ac = d.sb.accounts[acc]
        st.markdown(f"- Part of: **{', '.join(d.sem.parents(acc)) or 'nothing (top level)'}**\n"
                    f"- Contract on its own record: `{ac['contract_ref']}`\n"
                    f"- Covered by (deduced through the hierarchy): **{', '.join(d.sem.contracts_covering(acc))}**\n"
                    f"- Licence (its own, never inherited): **{ac['licence_status']}**, expires {ac['licence_expiry']}")
    with s2:
        st.subheader("2. Ontology (OWL)")
        st.caption("northstar/semantics/02_ontology.ttl")
        st.code("ns:coveredBy owl:propertyChainAxiom ( ns:partOf ns:hasContract ) .   # contracts flow down\n"
                "# ...and deliberately no such axiom for licences.\n"
                "ns:GeneTherapy rdfs:subClassOf ns:ControlledProduct .\n"
                "ns:QuarantinedLot, ns:RecalledLot, ns:ExpiredLot rdfs:subClassOf ns:BlockedLot .", language="turtle")
        st.subheader("4. Guardrails (SHACL)")
        st.caption("One shape per rule, run before every action. northstar/semantics/04_guardrails_shacl.ttl")
        st.dataframe(pd.DataFrame(rule_catalogue(d.sem)), hide_index=True, width="stretch", height=330)
        st.subheader("Policy library")
        st.caption("Only documents in force are searchable.")
        st.dataframe(pd.DataFrame(d.policies.register()), hide_index=True, width="stretch")

# ------------------------------------------------------------------ evals
with tab_evals:
    path = ROOT / "evals" / "results.md"
    if path.exists():
        st.markdown(path.read_text())
    else:
        st.info("No results yet. Run:  python -m evals.run_evals")

# ------------------------------------------------------------------ ledger
with tab_ledger:
    st.caption("Every write the sandbox ERP has accepted in this session. The ERP itself checks nothing, like the real one.")
    if d.sb.ledger:
        st.dataframe(pd.DataFrame([{"ref": e["ref"], "endpoint": e["endpoint"], "params": json.dumps(e["params"])} for e in d.sb.ledger]),
                     hide_index=True, width="stretch")
    else:
        st.write("Nothing posted yet.")
