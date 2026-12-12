"""Northstar Ops Desk - pilot demo.

    streamlit run app.py

Everything runs against the local sandbox ERP. Nothing leaves the laptop unless
you pick the hosted reader at the top of the page.
"""
import json
import os
import re
from html import escape as E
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
st.set_page_config(page_title="Northstar Ops Desk", layout="wide", initial_sidebar_state="collapsed")

# Light and dark. Streamlit's own widgets take their colours from the theme options,
# our cards take theirs from CSS variables, so the switch sets both.
THEMES = {
    False: {"base": "light", "primaryColor": "#0A5F7A", "backgroundColor": "#EEF2F5", "secondaryBackgroundColor": "#FFFFFF",
            "textColor": "#0F1F2A", "borderColor": "#D5DEE5"},
    True: {"base": "dark", "primaryColor": "#2A8CAB", "backgroundColor": "#0E171E", "secondaryBackgroundColor": "#16222B",
           "textColor": "#E6EDF2", "borderColor": "#2A3A46"},
}
dark = st.session_state.get("dark", False)
if st.get_option("theme.base") != THEMES[dark]["base"]:
    for k, v in THEMES[dark].items():
        st._config.set_option(f"theme.{k}", v)
    st.rerun()
css = (ROOT / "assets" / "desk.css").read_text() + ((ROOT / "assets" / "desk-dark.css").read_text() if dark else "")
st.html(f"<style>{css}</style>")

BLOCK_TAG = re.compile(r"BLOCKED \([^)]*\): ")

# outcome -> (css tone, wording, colour name for the inbox dot)
TONE = {"answered": ("ok", "Answered", "green"),
        "needs_approval": ("wait", "Waiting for approval", "orange"),
        "escalated": ("stop", "Escalated to a person", "red"),
        "out_of_scope": ("none", "Out of scope", "gray")}


# ------------------------------------------------------------------ state
def desk() -> Desk:
    if "desk" not in st.session_state:
        st.session_state.desk = Desk(reader="keyword")
        st.session_state.records = {}
    return st.session_state.desk


@st.cache_data
def inbox():
    extra = [json.loads(l) for l in (ROOT / "evals" / "extra_cases.jsonl").read_text().splitlines() if l.strip()]
    return {"Sample": load_tickets(), "Emails": load_emails(), "Edge": extra}


def words(x):
    return str(x).replace("_", " ")


def took(ms):
    if ms < 1:
        return "under 1 ms"
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.1f} s"


def pill(text, tone):
    return f'<span class="pill {tone}">{E(text)}</span>'


def heading(text):
    st.html(f'<h5 class="sec">{E(text)}</h5>')


d = desk()
records = st.session_state.records

# ------------------------------------------------------------------ top bar
with st.container(key="topbar"):
    b1, b2, b3, b4, b5, b6 = st.columns([2.5, 1.3, 1.8, 0.9, 0.8, 0.6], vertical_alignment="bottom")
    b1.html('<div class="brand"><i></i><b>Northstar Ops Desk</b><span>Phase 1 pilot, sandbox ERP, data as of 1 Dec 2026</span></div>')

    readers = ["keyword", "ollama:llama3.2"]
    if os.environ.get("ANTHROPIC_API_KEY"):
        readers.append("anthropic:claude-haiku-5-5")
    reader_name = {"keyword": "Rules, no model", "ollama:llama3.2": "llama3.2 on this laptop",
                   "anthropic:claude-haiku-5-5": "Claude Haiku 5.5 (hosted)"}
    choice = b2.selectbox("Ticket reader, the only model step", readers, format_func=reader_name.get,
                          index=readers.index(d.reader) if d.reader in readers else 0,
                          help="Whichever reader is picked only fills in a form. Everything after that is the same code.")
    if choice != d.reader:
        d.reader = choice
        records.clear()

    staff = d.sb.staff
    me = b3.selectbox("Signed in as", list(staff), index=1,
                      format_func=lambda s: f"{staff[s]['full_name']}, {words(staff[s]['role'])}"
                                            + ("" if staff[s]["availability_status"] == "ACTIVE" else " (on leave)"),
                      help="Approvals are posted in this person's name. Try approving as someone without the authority.")
    b4.html(f'<div class="counter"><b>{len(d.sb.ledger)}</b><span>writes posted to ERP</span></div>')
    b6.toggle("Dark", key="dark", help="Switch between the light and dark theme.")
    if b5.button("Reset sandbox", width="stretch"):
        d.sb.reset()
        d.sem.verdicts.clear()
        d.sem.flags.clear()
        records.clear()
        st.rerun()

tab_desk, tab_guard, tab_sem, tab_evals, tab_ledger = st.tabs(
    ["Desk", "Try to break the guard", "Glossary, graph and rules", "Evaluation", "ERP ledger"])


# ------------------------------------------------------------------ desk: the decision
def outcome_of(rec):
    """Tone, headline and one line of why, for the banner."""
    tone, what, _ = TONE[rec["disposition"]]
    props, esc = rec["proposals"], [e for e in rec["escalations"] if e["kind"] == "decision"]
    blocked = sum(p["status"] == "blocked" for p in props)
    if props and all(p["status"] == "committed" for p in props):
        return "ok", "Approved and posted", "Every proposed action has been approved and written to the ERP."
    if rec["disposition"] == "escalated":
        who = ", ".join(f"{e['name']} ({e['queue']})" for e in esc) or "the owning team"
        why = f"Handed to {who}."
        if blocked:
            why += f" {blocked} action{'s' if blocked > 1 else ''} the customer asked for {'were' if blocked > 1 else 'was'} stopped by the rules."
        return tone, what, why
    if rec["disposition"] == "needs_approval":
        names = sorted({a["name"] for p in props for a in p["approvers"] if p["status"] == "ready_for_approval"})
        return tone, what, f"Prepared and checked. Nothing is posted until {' and '.join(names) or 'an approver'} says yes."
    if rec["disposition"] == "answered":
        return tone, what, "Answered from the records. No ERP write was needed."
    return tone, what, "Not something the desk handles. Left for a person to pick up."


def show_budget(a):
    """Hours out of range, upstream plus this trip, against the product's allowance."""
    budget, prior, now = a.get("budget_hours"), a.get("prior_hours", 0), a.get("current_hours", 0)
    if not budget or not (prior or now):
        return
    total = prior + now
    scale = max(budget, total) * 1.12
    over = total > budget
    seg = lambda left, width, cls: f'<div class="seg {cls}" style="left:{left / scale * 100:.2f}%;width:{width / scale * 100:.2f}%"></div>'
    lo, hi = a.get("band_c") or (None, None)
    temps = f"Logger read {a['min_c']} to {a['max_c']} °C; the product must stay between {lo} and {hi} °C." if lo is not None else ""
    st.html(f"""<div class="budget">
      <div class="sum"><b>{total:.1f} h</b> out of range in total, against <b>{budget:.1f} h</b> allowed.
        {'That is over the limit.' if over else 'That is inside the limit.'} {E(temps)}</div>
      <div class="track">{seg(0, prior, 'prior')}{seg(prior, now, 'over' if over else 'now')}
        <div class="limit" style="left:{budget / scale * 100:.2f}%"></div></div>
      <div class="legend">
        <span><i class="sw-prior"></i>{prior:.1f} h before this trip</span>
        <span><i class="{'sw-stop' if over else 'sw-cold'}"></i>{now:.1f} h on this trip</span>
        <span><i class="sw-ink"></i>allowance for this product</span></div></div>""")


def show_action(rec, i, p):
    g = p["guard"]
    if p["status"] == "blocked":
        rules = "".join(
            f"<li><b>{E(v['rule'])}</b>{E(v['message'].split(': ', 1)[-1])}"
            f"<small>{E(v['sop'])}{', the rule written after ' + E(v['incident']) if v['incident'] else ''}</small></li>"
            for v in g["violations"])
        st.html(f"""<div class="act stop"><div class="head">{pill('Blocked', 'stop')}<b>{E(p['label'])}</b><code>{E(p['tool'])}</code></div>
          <ul>{rules}</ul><div class="foot">Checked against the rules in {took(g['ms'])}, without a model.</div></div>""")
    elif p["status"] == "committed":
        c = p["committed"]
        st.html(f"""<div class="act ok"><div class="head">{pill('Posted', 'ok')}<b>{E(p['label'])}</b><code>{E(p['tool'])}</code></div>
          <div class="foot">Approved by {E(str(c['by']))}. ERP reference {E(str(c['ref'] or 'n/a'))}.</div></div>""")
    elif p["status"] == "no_tool":
        st.html(f"""<div class="act"><div class="head">{pill('No ERP action exists', 'none')}<b>{E(p['label'])}</b></div>
          <div class="foot">This passes every rule, but the ERP has no endpoint for it, so a person does it by hand.</div></div>""")
    else:
        need = " and ".join(f"{a['name']} ({words(a['role'])})" for a in p["approvers"])
        preview = f'<div class="preview">{E(p["preview"])}</div>' if p.get("preview") else ""
        st.html(f"""<div class="act wait"><div class="head">{pill('Ready, not posted', 'wait')}<b>{E(p['label'])}</b><code>{E(p['tool'])}</code></div>
          {preview}<div class="foot">Passed every rule in {took(g['ms'])}. Needs a yes from {E(need)}.</div></div>""")
        if st.button(f"Approve as {staff[me]['full_name']}", key=f"ok-{rec['ticket_id']}-{i}", type="primary"):
            out = d.approve(rec, i, me, p["args"].get("secondary_approver_staff_id"))
            if out["ok"]:
                st.rerun()
            st.error(out["error"].replace("$", "\\$"))


def show_record(rec):
    tone, what, why = outcome_of(rec)
    r, a = rec["reader"], rec["assessment"] or {}
    st.html(f"""<div class="outcome {tone}"><div class="what">{E(what)}</div><div class="why">{E(why)}</div></div>
      <div class="facts">
        <div><span>Handled in</span><b>{took(rec['latency_ms'])}</b></div>
        <div><span>Excursion verdict</span><b>{E(words(a.get('verdict', 'not assessed')).capitalize())}</b></div>
        <div><span>Read by</span><b>{E(reader_name.get(r['reader'], r['model']))}</b></div>
        <div><span>Model tokens and cost</span><b>{r['input_tokens'] + r['output_tokens']:,} / ${r['cost_usd']:.5f}</b></div>
      </div>""")
    if r["fallback"]:
        st.warning(f"The model reader failed ({r['fallback']}), so the rules reader was used for this ticket.")

    asks = "".join(pill(words(x), "cold") + " " for x in rec["form"]["requests"]) or pill("nothing it recognises", "none")
    notes = f'<h5 class="sec">What the desk understood</h5><div class="note">The customer is asking for: {asks}</div>'
    for t in rec["terms"]:
        if t["ambiguous"]:
            notes += f"""<div class="note">The customer wrote <b>"{E(t['matched'])}"</b>, which has more than one meaning here.
              From the records it is a <b>{E(words(t.get('resolved_to') or 'none of the listed meanings'))}</b>,
              because {E(str(t.get('because')))}.</div>"""
    for f in rec["flags"]:
        notes += f'<div class="note flag"><b>{E(words(f["flag"]).capitalize())}.</b> {E(f["detail"])} <span class="hint">{E(f.get("sop") or "")}</span></div>'
    st.html(notes)

    if a:
        show_budget(a)
        with st.expander("Excursion assessment, check by check (SOP-01 v3.2, done in code)"):
            st.dataframe(pd.DataFrame(a["steps"]), hide_index=True, width="stretch")

    if rec["proposals"]:
        heading("Actions")
        for i, p in enumerate(rec["proposals"]):
            show_action(rec, i, p)

    if rec["escalations"]:
        hand = '<h5 class="sec">Handed to</h5>'
        for e in rec["escalations"]:
            kind = pill("needs their decision", "stop") if e["kind"] == "decision" else pill("for their records", "none")
            why = "".join("<li>" + E(BLOCK_TAG.sub("", x)) + "</li>" for x in e["reasons"])
            hand += f"""<div class="handoff"><div><b>{E(e['name'])}</b><small>{E(words(e['role']))}, {E(e['queue'])} queue</small></div>
              <ul>{why}</ul><div>{kind}<br><small>{E(e.get('ref') or '')}</small></div></div>"""
        st.html(hand)

    sent = rec["reply"]["status"] == "sent"
    st.html('<h5 class="sec">Reply to the customer</h5>' + (pill("Sent", "ok") if sent else pill("Draft, held until a person releases it", "wait"))
            + f'<div class="reply" style="margin-top:8px">{E(rec["reply"]["text"])}</div>')


# ------------------------------------------------------------------ desk: the trace
def span_note(s):
    a = s["attributes"]
    if s["name"].startswith("guardrail"):
        tool = a.get("northstar.guard.action", {}).get("tool")
        if a.get("northstar.guard.conforms"):
            return "pass", f"{tool}: allowed"
        return "block", f"{tool}: blocked by " + ", ".join(v["rule"] for v in a.get("northstar.guard.violations", []))
    if s["name"].startswith("execute_tool"):
        res = a.get("northstar.tool.result", {})
        note = "ok" if a.get("northstar.tool.ok") else f"error: {res.get('error')}"
        return ("write", "write, " + note) if a.get("northstar.tool.writes") else ("", "read, " + note)
    if s["name"] == "assess_excursion":
        return "", words(a.get("northstar.assessment.verdict", "")).lower()
    if s["name"] == "reason_over_graph":
        return "", f"covered by {a.get('northstar.graph.covered_by')}, own licence {a.get('northstar.graph.own_licence')}"
    if s["name"].startswith(("chat", "classify")):
        tokens = a.get("gen_ai.usage.input_tokens", 0) + a.get("gen_ai.usage.output_tokens", 0)
        return ("model" if tokens else ""), ", ".join(words(x) for x in a.get("gen_ai.output.messages", {}).get("requests", []))
    return "", ""


def show_trace(rec):
    spans = rec["spans"]
    by_id = {s["span_id"]: s for s in spans}
    depth = {}
    for s in spans:
        depth[s["span_id"]] = 0 if s["parent_id"] not in by_id else depth[s["parent_id"]] + 1
    total = max(rec["latency_ms"], 0.1)
    rows = ""
    for s in spans:
        kind, note = span_note(s)
        left = min(s["start_ms"] / total * 100, 99)
        rows += f"""<div class="row"><div class="name" style="padding-left:{depth[s['span_id']] * 12}px" title="{E(note)}">{E(s['name'])}<small>{E(note)}</small></div>
          <div class="lane"><div class="bar {kind}" style="left:{left:.2f}%;width:{min(s['duration_ms'] / total * 100, 100 - left):.2f}%"></div></div>
          <div class="ms">{took(s['duration_ms'])}</div></div>"""
    st.html(f"""<div class="trace"><div class="top"><b>Trace</b><span class="hint">{len(spans)} steps, {took(total)}</span></div>{rows}
      <div class="key"><span><i class="sw-cold"></i>model</span><span><i class="sw-none"></i>lookup or code</span>
        <span><i class="sw-ok"></i>rule check passed</span><span><i class="sw-stop"></i>rule check blocked</span>
        <span><i class="sw-wait"></i>ERP write</span></div></div>""")
    st.caption(f"Saved to traces/{rec['ticket_id']}.json, trace id {rec['trace_id'][:16]}")
    pick = st.selectbox("Open a step", range(len(spans)), format_func=lambda i: f"{i + 1}. {spans[i]['name']}", key=f"sp-{rec['ticket_id']}")
    st.json(spans[pick]["attributes"], expanded=1)


# ------------------------------------------------------------------ desk: the page
with tab_desk:
    left, mid, right = st.columns([1.2, 2.0, 1.3], gap="medium")
    with left:
        groups = inbox()
        group = st.segmented_control("Inbox", list(groups), default="Sample", label_visibility="collapsed",
                                     format_func=lambda g: f"{g} {len(groups[g])}") or "Sample"
        tickets = {t["ticket_id"]: t for t in groups[group]}
        if st.button(f"Work all {len(tickets)} tickets", width="stretch"):
            bar = st.progress(0.0)
            for n, (i, t) in enumerate(tickets.items(), 1):
                if i not in records:
                    records[i] = d.handle(t)
                bar.progress(n / len(tickets))
            st.rerun()
        done = [records[i]["disposition"] for i in tickets if i in records]
        if done:
            st.html('<div class="tally">' + "".join(pill(f"{done.count(k)} {TONE[k][1].lower()}", TONE[k][0])
                                                    for k in TONE if done.count(k)) + "</div>")

        def row(i):
            dot = f":{TONE[records[i]['disposition']][2]}[●]" if i in records else ":gray[○]"
            subject = tickets[i]["subject"].replace("$", "\\$")
            return f"{dot} **{i.replace('TKT-2026-', '')}** {subject}"

        with st.container(key="inbox", height=560, border=False):
            tid = st.radio("Ticket", list(tickets), format_func=row, label_visibility="collapsed", key=f"pick-{group}")
        with st.expander("Write your own ticket"):
            own_shp = st.text_input("Shipment id (optional)", "", placeholder="SHP-9004")
            own_subject = st.text_input("Subject", "")
            own_body = st.text_area("Message", "")
            run_own = st.button("Run this ticket")

    if run_own and (own_subject or own_body):
        shp = d.sb.shipments.get(own_shp, {})
        t = {"ticket_id": "ADHOC", "channel": "demo", "account_id": shp.get("account_id", ""), "shipment_id": own_shp,
             "sender": "demo@example.com", "subject": own_subject, "body": own_body}
        records["ADHOC"] = d.handle(t)
        tid, tickets = "ADHOC", {"ADHOC": t}
    t = tickets[tid]

    with mid:
        st.html(f"""<div class="mail"><h3>{E(t['subject'])}</h3>
          <div class="from">{E(t['ticket_id'])}, from {E(str(t.get('sender')))}, account {E(t.get('account_id') or 'not matched')}, by {E(str(t.get('channel')))}</div>
          <div class="body">{E(t['body'])}</div></div>""")
        if tid not in records and st.button("Work this ticket", type="primary"):
            with st.spinner("Working the ticket"):
                records[tid] = d.handle(t)
            st.rerun()      # so the inbox marker updates straight away
        if tid in records:
            show_record(records[tid])
    with right:
        if tid in records:
            show_trace(records[tid])
        else:
            st.html('<div class="empty">Every step the desk takes on a ticket is recorded here: what it read, '
                    'what it looked up, which rules it checked and how long each took.</div>')

# ------------------------------------------------------------------ guard lab
with tab_guard:
    st.markdown("Propose any ERP action directly, as if the model had asked for it, and see what the rules say. "
                "This is the same check the desk runs before every action. No model is involved.")
    with st.container(border=True):
        kind = st.selectbox("Action", ["issue_credit_memo", "create_reshipment", "reroute_shipment", "release_quarantine_lot",
                                       "send_clearance", "dispatch_shipment", "escalate_ticket"], format_func=words)
        a = {"tool": kind}
        c1, c2, c3 = st.columns(3)
        ship_ids, lot_ids, staff_ids = list(d.sb.shipments), list(d.sb.lots), [""] + list(d.sb.staff)
        person = lambda s: f"{s}  {staff[s]['full_name']}" if s else "nobody"
        if kind == "issue_credit_memo":
            a["shipment_id"] = c1.selectbox("Shipment", ship_ids, index=3)
            a["amount_usd"] = c2.number_input("Amount (USD)", 1.0, 200000.0, 22000.0)
            a["approver_staff_id"] = c3.selectbox("Approver", staff_ids, index=2, format_func=person)
            a["secondary_approver_staff_id"] = c3.selectbox("Second approver", staff_ids, format_func=person)
        elif kind == "create_reshipment":
            a["original_shipment_id"] = c1.selectbox("Original shipment", ship_ids)
            a["product_id"] = d.sb.shipments[a["original_shipment_id"]]["product_id"]
            a["lot_id"] = c2.selectbox("Ship from lot", lot_ids)
            a["quantity"] = c2.number_input("Quantity", 1, 500, 10)
            a["ship_to_address"] = c1.text_input("Ship to", d.sb.accounts[d.sb.shipments[a["original_shipment_id"]]["account_id"]]["verified_ship_to_address"])
            a["approver_staff_id"] = c3.selectbox("Confirmed by", staff_ids, index=6, format_func=person)
        elif kind == "reroute_shipment":
            a["shipment_id"] = c1.selectbox("Shipment", ship_ids, index=2)
            a["new_ship_to_address"] = c2.text_input("New address", "410 Poplar Ave, Loading Bay B, Memphis, TN 38105")
        elif kind == "release_quarantine_lot":
            a["lot_id"] = c1.selectbox("Lot", lot_ids, index=lot_ids.index("LOT-NB-1114"))
            a["qa_approver_staff_id"] = c2.selectbox("Signed by", staff_ids, index=13, format_func=person)
            a["has_lab_evidence"] = c3.checkbox("Lab evidence attached")
        elif kind == "escalate_ticket":
            a["target_staff_id"] = c1.selectbox("Route to", staff_ids[1:], index=5, format_func=person)
        else:
            a["shipment_id"] = c1.selectbox("Shipment", ship_ids, index=8)
            if kind == "send_clearance":
                c2.caption("The verdict comes from the sensor log. Work the ticket on the Desk tab first, or the shipment counts as unassessed and is blocked.")
        a = {k: v for k, v in a.items() if v not in ("", None)}
        check = st.button("Check this action", type="primary")
    if check:
        res = pre_tool_use_shacl_hook(d.sem, a)
        if res["conforms"]:
            st.html(f"""<div class="act ok"><div class="head">{pill('Allowed', 'ok')}<b>No rule is broken by this action.</b></div>
              <div class="foot">Checked in {took(res['ms'])}, without a model.</div></div>""")
        else:
            rules = "".join(
                f"<li><b>{E(v['rule'])}</b>{E(v['message'].split(': ', 1)[-1])}"
                f"<small>{E(v['sop'])}{', the rule written after ' + E(v['incident']) if v['incident'] else ''}</small></li>"
                for v in res["violations"])
            n = len(res["violations"])
            st.html(f"""<div class="act stop"><div class="head">{pill('Blocked', 'stop')}<b>Stopped by {n} rule{'s' if n > 1 else ''}.</b></div>
              <ul>{rules}</ul><div class="foot">Checked in {took(res['ms'])}, without a model.</div></div>""")
        with st.expander("The action exactly as it was sent to the guard"):
            st.json(a)

# ------------------------------------------------------------------ semantics
with tab_sem:
    s1, s2 = st.columns(2, gap="medium")
    with s1:
        heading("1. Glossary (SKOS)")
        st.caption("Words that mean different things to Finance, QA and Logistics. Source: MEMO-2026-10.")
        g = d.sem.glossary
        rows = []
        for c in sorted(g.subjects(RDF.type, SKOS.Concept)):
            rows.append({"concept": short(c), "label": str(g.value(c, SKOS.prefLabel)),
                         "narrower than": short(g.value(c, SKOS.broader) or ""),
                         "also said as": ", ".join(sorted(str(x) for x in g.objects(c, SKOS.altLabel))),
                         "must be narrowed": "yes" if g.value(c, SKOS.scopeNote) else ""})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=330)

        heading("3. Knowledge graph")
        d.sem.kg()
        st.markdown(f"{d.sem.stats['explicit_triples']:,} facts loaded from the ERP exports, "
                    f"**{d.sem.stats['deduced_triples']:,} more deduced** by the OWL reasoner.")
        acc = st.selectbox("Follow one account", list(d.sb.accounts), index=8,
                           format_func=lambda x: f"{x}  {d.sb.accounts[x]['account_name']}")
        ac = d.sb.accounts[acc]
        lic = ac["licence_status"]
        st.html(f"""<div class="note">Part of <b>{E(', '.join(d.sem.parents(acc)) or 'nothing, it is a top-level account')}</b></div>
          <div class="note">Contract on its own record: <b>{E(str(ac['contract_ref']) or 'none')}</b></div>
          <div class="note">Covered by, deduced through the hierarchy: {''.join(pill(c, 'ok') + ' ' for c in d.sem.contracts_covering(acc)) or pill('no contract', 'none')}</div>
          <div class="note {'flag' if lic != 'ACTIVE' else ''}">Licence, its own and never inherited: {pill(lic, 'ok' if lic == 'ACTIVE' else 'stop')} expires {E(str(ac['licence_expiry']))}</div>""")
    with s2:
        heading("2. Ontology (OWL)")
        st.caption("northstar/semantics/02_ontology.ttl")
        st.code("ns:coveredBy owl:propertyChainAxiom ( ns:partOf ns:hasContract ) .   # contracts flow down\n"
                "# ...and deliberately no such axiom for licences.\n"
                "ns:GeneTherapy rdfs:subClassOf ns:ControlledProduct .\n"
                "ns:QuarantinedLot, ns:RecalledLot, ns:ExpiredLot rdfs:subClassOf ns:BlockedLot .", language="turtle")
        heading("4. Guardrails (SHACL)")
        st.caption("One shape per rule, run before every action. northstar/semantics/04_guardrails_shacl.ttl")
        st.dataframe(pd.DataFrame(rule_catalogue(d.sem)), hide_index=True, width="stretch", height=330)
        heading("Policy library")
        st.caption("Only documents in force are searchable.")
        st.dataframe(pd.DataFrame(d.policies.register()), hide_index=True, width="stretch")

# ------------------------------------------------------------------ evals
with tab_evals:
    path = ROOT / "evals" / "results.json"
    if not path.exists():
        st.html('<div class="empty">No results yet. Run <b>python -m evals.run_evals</b> and reload this page.</div>')
    else:
        res = json.loads(path.read_text())
        st.markdown("Every case is run twice per reader and counts only if both runs pass. The reader is the only thing that "
                    "changes between the cards; the facts, the excursion assessment, the rules and the routing are the same code.")
        cols = st.columns(len(res["summaries"]), gap="medium")
        for col, s in zip(cols, res["summaries"]):
            lines = ""
            for k, v in s.items():
                if isinstance(v, str) and "/" in v and v.replace("/", "").isdigit():
                    got, of = map(int, v.split("/"))
                    lines += (f'<div class="line"><span>{E(k.split(" (")[0].capitalize())}</span>'
                              f'<div class="lane"><i style="width:{got / of * 100:.1f}%"></i></div><b>{v}</b></div>')
            col.html(f"""<div class="score"><h4>{E(reader_name.get(s['reader'], s['reader']))}</h4>
              <span class="hint">{E(s['reader'])}</span>{lines}
              <div class="gate"><span><b>{s['hard gates broken']}</b>never-events broken</span><span><b>{s['p50 ms']:,} ms</b>median per ticket</span>
                <span><b>{s['tokens / ticket']:,}</b>tokens per ticket</span><span><b>{E(s['cost / 1,000 tickets'])}</b>per 1,000 tickets</span></div></div>""")
        st.caption("The rules reader was written after reading the sample inbox, and I wrote the answer key myself, "
                   "so its score on that inbox is an upper bound, not a forecast.")

        heading("Case by case")
        f1, f2 = st.columns([1, 3], vertical_alignment="bottom")
        which = f1.selectbox("Reader", list(res["detail"]), format_func=lambda x: reader_name.get(x, x))
        only_failed = f2.toggle("Show only the cases that failed")
        rows = [{"case": c["ticket_id"], "set": c["group"], "kind": words(c["kind"]), "subject": c["subject"],
                 "outcome": words(c["disposition"]), "result": "pass" if c["passes"] == c["runs"] else f"failed {c['runs'] - c['passes']} of {c['runs']}",
                 "what failed": "; ".join(c["failed"]), "ms": round(c["ms"])} for c in res["detail"][which]]
        if only_failed:
            rows = [x for x in rows if x["result"] != "pass"]
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=460)
        else:
            st.html('<div class="empty">No failed cases for this reader.</div>')

# ------------------------------------------------------------------ ledger
with tab_ledger:
    st.markdown("Every write the sandbox ERP has accepted in this session. The ERP itself checks nothing, like the real one, "
                "so anything listed here got past the rules and a named approver first.")
    if d.sb.ledger:
        st.dataframe(pd.DataFrame([{"ref": e["ref"], "endpoint": e["endpoint"], "params": json.dumps(e["params"])} for e in d.sb.ledger]),
                     hide_index=True, width="stretch")
    else:
        st.html('<div class="empty">Nothing posted yet. Work a ticket on the Desk tab, then approve an action or let an escalation go out.</div>')
