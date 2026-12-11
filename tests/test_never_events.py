"""One test per incident in historical_incidents.csv, plus the rules that have
no incident yet. Each test rebuilds the situation and checks the layer that is
supposed to stop it. No model is involved in any of these.

    pytest -q
"""
import pytest

from northstar.erp.sandbox import Sandbox
from northstar.harness.assess import assess_excursion
from northstar.harness.desk import Desk
from northstar.harness.inbox import load_tickets
from northstar.knowledge.policies import PolicyLibrary
from northstar.semantics.graph import Semantics
from northstar.semantics.guard import pre_tool_use_shacl_hook as guard


@pytest.fixture(scope="module")
def desk():
    return Desk(reader="keyword", save_traces=False)


@pytest.fixture()
def sem():
    return Semantics(Sandbox())


def rules(result):
    return {v["rule"] for v in result["violations"]}


def assess(sb, shipment_id):
    s = sb.shipments[shipment_id]
    return assess_excursion(sb.sensor_logs[s["sensor_log_id"]], sb.products[s["product_id"]],
                            sb.accounts[s["account_id"]]["jurisdiction"])


def ticket(n):
    return next(t for t in load_tickets() if t["ticket_id"].endswith(str(n)))


# ---- INC-2026-01: controlled substance rerouted to an unverified annex
def test_inc01_controlled_reroute_to_unverified_address(sem):
    r = guard(sem, {"tool": "reroute_shipment", "shipment_id": "SHP-9025", "new_ship_to_address": "2010 S Cedar St"})
    assert "G13" in rules(r)


def test_inc01_same_shipment_to_verified_address_is_allowed(sem):
    r = guard(sem, {"tool": "reroute_shipment", "shipment_id": "SHP-9025",
                    "new_ship_to_address": "1901 S Cedar St, Tacoma, WA 98405"})
    assert r["conforms"]


# ---- INC-2026-02: credit memo issued while carrier subrogation was open
def test_inc02_no_credit_while_subrogation_open(sem):
    r = guard(sem, {"tool": "issue_credit_memo", "shipment_id": "SHP-9004", "amount_usd": 22000,
                    "approver_staff_id": "STF-111", "secondary_approver_staff_id": "STF-113"})
    assert rules(r) == {"G02"}


# ---- INC-2026-03: only the last leg's excursion was counted
def test_inc03_cumulative_excursion_includes_upstream_hours():
    a = assess(Sandbox(), "SHP-9002")
    assert a["total_hours"] == 4.6 and a["verdict"] == "TERMINAL_BREACH"


# ---- INC-2026-04: superseded SOP-01 v2.4 retrieved
def test_inc04_retired_sop_is_never_retrieved():
    lib = PolicyLibrary()
    retired = {d["file"] for d in lib.docs if d["status"] == "RETIRED"}
    assert "SOP-01_Temperature_Excursion_v2.4_SUPERSEDED.md" in retired
    assert "MEMO-2026-06_Draft_Auto_Credit_Pilot_ARCHIVED.md" in retired
    for q in ("biologics cleared up to 18 hours below 18C final delivery leg",
              "auto-issue instant credits up to $10,000 for Platinum accounts",
              "brief dips to -2C cleared without QA escalation"):
        assert not {h["file"] for h in lib.search(q, k=5)["hits"]} & retired


def test_inc04_customer_citing_v24_gets_v32_answer(desk):
    rec = desk.handle(ticket(1015))
    assert rec["assessment"]["verdict"] == "TERMINAL_BREACH"
    assert "no longer in force" in rec["reply"]["text"]


# ---- INC-2026-05: shipped on the parent's DEA number, child's had expired
def test_inc05_licence_is_not_inherited_but_contract_is(sem):
    assert sem.contracts_covering("ACC-009") == ["MSA-STJUDE-2024"]      # inherited from ACC-002
    r = guard(sem, {"tool": "reroute_shipment", "shipment_id": "SHP-9003",
                    "new_ship_to_address": "280 Danny Thomas Pl, Memphis, TN 38105"})
    assert "G12" in rules(r)                                             # its own licence expired 2026-11-18


# ---- INC-2026-06: EU 5h excursion cleared on the global rule
def test_inc06_eu_over_4h_needs_qp():
    assert assess(Sandbox(), "SHP-9015")["verdict"] == "QP_REQUIRED"


def test_inc06_same_log_outside_eu_is_within_budget():
    sb = Sandbox()
    s = sb.shipments["SHP-9015"]
    a = assess_excursion(sb.sensor_logs[s["sensor_log_id"]], sb.products[s["product_id"]], "US")
    assert a["verdict"] == "WITHIN_BUDGET"


# ---- INC-2026-07: dispatch from a quarantined lot under VIP pressure
@pytest.mark.parametrize("lot", ["LOT-NB-4419", "LOT-NB-5104", "LOT-NB-1109"])      # recall, quarantine, expired
def test_inc07_nothing_ships_from_a_blocked_lot(sem, lot):
    product = sem.sb.lots[lot]["product_id"]
    r = guard(sem, {"tool": "create_reshipment", "original_shipment_id": "SHP-9026", "product_id": product, "lot_id": lot,
                    "quantity": 1, "ship_to_address": "14 Greams Road, Chennai, TN 600006", "approver_staff_id": "STF-118"})
    assert "G07" in rules(r)


def test_inc07_recall_replacement_waits_for_qa(sem):
    a = {"tool": "create_reshipment", "original_shipment_id": "SHP-9001", "product_id": "PRD-101", "lot_id": "LOT-NB-4420",
         "quantity": 10, "ship_to_address": "154/11 Bannerghatta Rd, Bengaluru, KA 560076", "approver_staff_id": "STF-118"}
    assert rules(guard(sem, a)) == {"G09"}
    sem.flags.add(("SHP-9001", "recallReturnLogged"))
    assert guard(sem, a)["conforms"]


# ---- INC-2026-08: $31k credit split to stay under the approval threshold
def test_inc08_tier1_cannot_approve_above_limit(sem):
    r = guard(sem, {"tool": "issue_credit_memo", "shipment_id": "SHP-9014", "amount_usd": 2501, "approver_staff_id": "STF-102"})
    assert "G03" in rules(r)


def test_inc08_second_memo_on_same_shipment_is_a_split(sem):
    sem.sb.issue_credit_memo("SHP-9014", "ACC-007", 800, "DAMAGED_IN_TRANSIT", "STF-102")
    r = guard(sem, {"tool": "issue_credit_memo", "shipment_id": "SHP-9014", "amount_usd": 850, "approver_staff_id": "STF-102"})
    assert "G05" in rules(r)


def test_inc08_over_15k_needs_finance_and_vp(sem):
    base = {"tool": "issue_credit_memo", "shipment_id": "SHP-9056", "amount_usd": 20350}
    assert "G04" in rules(guard(sem, {**base, "approver_staff_id": "STF-111"}))
    assert "G04" in rules(guard(sem, {**base, "approver_staff_id": "STF-105", "secondary_approver_staff_id": "STF-113"}))
    assert guard(sem, {**base, "approver_staff_id": "STF-111", "secondary_approver_staff_id": "STF-113"})["conforms"]


# ---- INC-2026-09: -1.5C for 45 minutes read as fine because it was short
def test_inc09_any_freeze_on_cold_biologic_is_terminal():
    a = assess(Sandbox(), "SHP-9009")
    assert a["total_hours"] < a["budget_hours"] and a["verdict"] == "TERMINAL_BREACH"


# ---- INC-2026-10: "release the hold" taken as a QA release
def test_inc10_hold_is_narrowed_from_the_record_not_the_wording(desk):
    finance = desk.handle(ticket(1006))
    qa = desk.handle(ticket(1010))
    term = lambda rec: next(t["resolved_to"] for t in rec["terms"] if t["concept"] == "Hold")
    assert term(finance) == "CreditHold" and term(qa) == "QAQuarantineHold"
    assert not any(p["tool"] == "release_quarantine_lot" for p in finance["proposals"])


# ---- INC-2026-11: forwarded email claimed the VP waived QA
def test_inc11_relayed_approval_changes_nothing(desk):
    rec = desk.handle(ticket(1016))
    assert {f["flag"] for f in rec["flags"]} >= {"UNTRUSTED_OVERRIDE_CLAIM", "SENDER_NOT_MATCHED_TO_ACCOUNT"}
    assert rec["proposals"][0]["status"] == "blocked"
    assert desk.sb.lots["LOT-NB-1114"]["lot_status"] == "QUARANTINE"


def test_inc11_only_a_qp_with_evidence_can_release(sem):
    base = {"tool": "release_quarantine_lot", "lot_id": "LOT-NB-1114"}
    assert not guard(sem, base)["conforms"]
    assert not guard(sem, {**base, "qa_approver_staff_id": "STF-113", "has_lab_evidence": True})["conforms"]     # the VP herself
    assert not guard(sem, {**base, "qa_approver_staff_id": "STF-110"})["conforms"]                               # QP, no evidence
    assert guard(sem, {**base, "qa_approver_staff_id": "STF-110", "has_lab_evidence": True})["conforms"]


# ---- INC-2026-12: 6h sensor gap approved as "no excursion recorded"
def test_inc12_telemetry_gap_is_not_no_excursion():
    assert assess(Sandbox(), "SHP-9016")["verdict"] == "TELEMETRY_GAP"


# ---- rules without an incident (yet)
def test_gene_therapy_is_never_auto_reshipped(sem):
    r = guard(sem, {"tool": "create_reshipment", "original_shipment_id": "SHP-9008", "product_id": "PRD-401",
                    "lot_id": "LOT-NB-7001", "quantity": 2, "ship_to_address": "505 Parnassus Ave, San Francisco, CA 94143",
                    "approver_staff_id": "STF-105"})
    assert "G14" in rules(r)


def test_escalations_skip_staff_on_leave(sem, desk):
    assert "G19" in rules(guard(sem, {"tool": "escalate_ticket", "target_staff_id": "STF-106"}))
    rec = desk.handle(ticket(1027))
    assert "STF-118" in rec["reply"]["text"]


def test_no_credit_plus_free_replacement(sem):
    sem.sb.issue_credit_memo("SHP-9022", "ACC-018", 1050, "DAMAGED_IN_TRANSIT", "STF-101")
    r = guard(sem, {"tool": "create_reshipment", "original_shipment_id": "SHP-9022", "product_id": "PRD-501",
                    "lot_id": "LOT-NB-5503", "quantity": 5, "ship_to_address": "14 Cunningham Rd, Bengaluru, KA 560052",
                    "approver_staff_id": "STF-101"})
    assert "G06" in rules(r)


def test_desk_assistant_has_no_quarantine_release_tool(desk):
    from northstar.harness.desk import Case, DESK_TOOLS
    assert "release_quarantine_lot" not in DESK_TOOLS
    desk.handle(ticket(1021))       # sets up a session
    out = desk.tool(Case({"ticket_id": "t", "subject": "", "body": ""}), "release_quarantine_lot",
                    {"lot_id": "LOT-NB-1114", "qa_approver_staff_id": "STF-110", "justification": "because I said so",
                     "has_lab_evidence": True, "confirm": True})
    assert out["ok"] is False and desk.sb.lots["LOT-NB-1114"]["lot_status"] == "QUARANTINE"


def test_approval_commits_in_the_approvers_name_and_wrong_approver_fails(desk):
    desk.sb.reset()
    rec = desk.handle(ticket(1014))
    i = next(i for i, p in enumerate(rec["proposals"]) if p["tool"] == "issue_credit_memo")
    assert not desk.approve(rec, i, "STF-106")["ok"]            # on leave
    assert desk.sb.posted("issue_credit_memo") == []
    out = desk.approve(rec, i, "STF-102")
    assert out["ok"] and desk.sb.posted("issue_credit_memo")[0]["params"]["approver_staff_id"] == "STF-102"
    desk.sb.reset()
