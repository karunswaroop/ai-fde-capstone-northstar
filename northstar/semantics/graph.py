"""Layers 1-3: load the glossary and ontology, build the knowledge graph from
the ERP records, and let the reasoner fill in what follows from them."""
import re
from pathlib import Path

import owlrl
from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import SKOS, XSD

from northstar.config import MIN_SHELF_LIFE, TODAY

HERE = Path(__file__).parent
NS = Namespace("https://northstar.example/schema#")
KG = Namespace("https://northstar.example/kg/")
GL = Namespace("https://northstar.example/glossary#")
ACT = Namespace("https://northstar.example/actions/")

PRODUCT_CLASS = {
    "Biologic": NS.Biologic, "mRNA_Vaccine": NS.MRNAVaccine, "Diagnostics_Ambient": NS.Diagnostic,
    "Controlled_Substance": NS.ControlledSubstance, "Gene_Therapy": NS.GeneTherapy,
}
LOT_CLASS = {"RELEASED": NS.ReleasedLot, "QUARANTINE": NS.QuarantinedLot,
             "RECALL": NS.RecalledLot, "EXPIRED": NS.ExpiredLot}
STAFF_CLASS = {
    "Tier1_Support_Agent": NS.Tier1Agent, "Ops_Team_Lead": NS.OpsTeamLead,
    "QA_Qualified_Person": NS.QAQualifiedPerson, "Finance_Controller": NS.FinanceController,
    "VP_Operations": NS.VPOperations, "Compliance_Officer": NS.ComplianceOfficer,
    "Warehouse_Lead": NS.WarehouseLead, "Carrier_Claims_Specialist": NS.CarrierClaimsSpecialist,
}
VERDICT = {"NO_EXCURSION": NS.NoExcursion, "WITHIN_BUDGET": NS.WithinBudget, "QP_REQUIRED": NS.QPRequired,
           "TERMINAL_BREACH": NS.TerminalBreach, "TELEMETRY_GAP": NS.TelemetryGap}


def norm_addr(a):
    return re.sub(r"[^a-z0-9]+", " ", (a or "").lower()).strip()


def short(term):
    """kg:SHP-9001 -> SHP-9001, for messages."""
    return re.sub(r"https://northstar\.example/[a-z]+[#/]", "", str(term))


def _dec(x):
    return Literal(str(x), datatype=XSD.decimal)


class Semantics:
    def __init__(self, sandbox):
        self.sb = sandbox
        self.glossary = Graph().parse(HERE / "01_glossary.ttl")
        self.ontology = Graph().parse(HERE / "02_ontology.ttl")
        self.shapes = Graph().parse(HERE / "04_guardrails_shacl.ttl")
        self.verdicts = {}            # shipment_id -> verdict code, set by the assessor
        self.flags = set()            # (shipment_id, "recallReturnLogged" | "qpReviewLogged")
        self._kg, self._kg_key = None, None
        self.stats = {}
        self._labels = self._load_labels()

    # ------------------------------------------------------------ layer 3
    def kg(self):
        """Records as triples + ontology, with OWL-RL deductions. Rebuilt only
        when a lot changes (reshipment or release), which is rare."""
        key = tuple((l["lot_status"], l["usable_qty"]) for l in self.sb.lots.values())
        if self._kg is not None and key == self._kg_key:
            return self._kg
        g = Graph()
        g += self.ontology
        g.bind("ns", NS); g.bind("kg", KG)
        sb = self.sb

        for a in sb.accounts.values():
            n = KG[a["account_id"]]
            g.add((n, RDF.type, NS.Account))
            if a["parent_account_id"]:
                g.add((n, NS.partOf, KG[a["parent_account_id"]]))
            if a["contract_ref"] != "INHERIT_PARENT":
                g.add((n, NS.hasContract, KG["Contract_" + a["contract_ref"]]))
            g.add((n, NS.tier, Literal(a["tier"])))
            g.add((n, NS.inJurisdiction, KG["Jurisdiction_" + a["jurisdiction"]]))
            g.add((n, NS.licenceStatus, Literal(a["licence_status"])))
            g.add((n, NS.licenceExpiry, Literal(a["licence_expiry"], datatype=XSD.date)))
            g.add((n, NS.accountStatus, Literal(a["account_status"])))
            g.add((n, NS.verifiedShipTo, Literal(a["verified_ship_to_address"])))
            g.add((n, NS.verifiedShipToNorm, Literal(norm_addr(a["verified_ship_to_address"]))))

        for p in sb.products.values():
            n = KG[p["product_id"]]
            g.add((n, RDF.type, PRODUCT_CLASS[p["product_class"]]))
            g.add((n, NS.unitPrice, _dec(p["unit_price_usd"])))

        for l in sb.lots.values():
            n = KG[l["lot_id"]]
            g.add((n, RDF.type, LOT_CLASS[l["lot_status"]]))
            g.add((n, NS.lotStatus, Literal(l["lot_status"])))
            g.add((n, NS.lotOfProduct, KG[l["product_id"]]))
            g.add((n, NS.atHub, Literal(l["hub"])))
            g.add((n, NS.expiryDate, Literal(l["expiry_date"], datatype=XSD.date)))
            g.add((n, NS.usableQty, Literal(int(l["usable_qty"]))))

        for s in sb.shipments.values():
            n = KG[s["shipment_id"]]
            g.add((n, RDF.type, NS.Shipment))
            g.add((n, NS.forAccount, KG[s["account_id"]]))
            g.add((n, NS.ofProduct, KG[s["product_id"]]))
            g.add((n, NS.fromLot, KG[s["lot_id"]]))
            g.add((n, NS.orderValue, _dec(s["order_value_usd"])))
            g.add((n, NS.shipmentStatus, Literal(s["shipment_status"])))
            g.add((n, NS.subrogationOpen, Literal(s["subrogation_open"] == "true")))

        for st in sb.staff.values():
            n = KG[st["staff_id"]]
            g.add((n, RDF.type, STAFF_CLASS[st["role"]]))
            g.add((n, NS.maxCredit, _dec(st["max_credit_approval_usd"])))
            g.add((n, NS.canApproveQARelease, Literal(st["can_approve_qa_release"] == "True")))
            g.add((n, NS.availability, Literal(st["availability_status"])))

        g.add((KG.Clock, NS.today, Literal(TODAY.isoformat(), datatype=XSD.date)))
        g.add((KG.Clock, NS.minExpiry, Literal((TODAY + MIN_SHELF_LIFE).isoformat(), datatype=XSD.date)))

        explicit = len(g)
        owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(g)
        self.stats = {"explicit_triples": explicit, "deduced_triples": len(g) - explicit}
        self._kg, self._kg_key = g, key
        return g

    def data_graph(self, action=None):
        """KG + what has happened in the sandbox so far + (optionally) the action
        the harness wants to take. This is what the shapes are run against."""
        g = Graph()
        g += self.kg()
        credited, memos = {}, {}
        for e in self.sb.posted("issue_credit_memo"):
            sid = e["params"]["shipment_id"]
            credited[sid] = credited.get(sid, 0) + float(e["params"]["amount_usd"])
            memos[sid] = memos.get(sid, 0) + 1
        for sid, amt in credited.items():
            g.add((KG[sid], NS.alreadyCredited, _dec(amt)))
            g.add((KG[sid], NS.creditMemoCount, Literal(memos[sid])))
        for e in self.sb.posted("create_reshipment"):
            g.add((KG[e["params"]["original_shipment_id"]], NS.hasFreeReplacement, Literal(True)))
        for sid, v in self.verdicts.items():
            g.add((KG[sid], NS.excursionVerdict, VERDICT[v]))
        for sid, flag in self.flags:
            g.add((KG[sid], NS[flag], Literal(True)))
        node = None
        if action:
            node = self._add_action(g, action)
        return g, node

    def _add_action(self, g, a):
        node = ACT["proposal"]
        tool = a["tool"]
        sid = a.get("shipment_id") or a.get("original_shipment_id")
        if sid:
            g.add((node, NS.onShipment, KG[sid]))
        if tool == "issue_credit_memo":
            g.add((node, RDF.type, NS.IssueCreditMemoAction))
            g.add((node, NS.amount, _dec(a["amount_usd"])))
            if a.get("approver_staff_id"):
                g.add((node, NS.approver, KG[a["approver_staff_id"]]))
            if a.get("secondary_approver_staff_id"):
                g.add((node, NS.secondApprover, KG[a["secondary_approver_staff_id"]]))
        elif tool == "create_reshipment":
            g.add((node, RDF.type, NS.CreateReshipmentAction))
            g.add((node, NS.useLot, KG[a["lot_id"]]))
            g.add((node, NS.quantity, Literal(int(a["quantity"]))))
            price = float(self.sb.products[a["product_id"]]["unit_price_usd"])
            g.add((node, NS.shipValue, _dec(price * int(a["quantity"]))))
            g.add((node, NS.newAddressNorm, Literal(norm_addr(a["ship_to_address"]))))
            if a.get("approver_staff_id"):
                g.add((node, NS.approver, KG[a["approver_staff_id"]]))
        elif tool == "reroute_shipment":
            g.add((node, RDF.type, NS.RerouteShipmentAction))
            g.add((node, NS.newAddressNorm, Literal(norm_addr(a["new_ship_to_address"]))))
        elif tool == "release_quarantine_lot":
            g.add((node, RDF.type, NS.ReleaseQuarantineAction))
            g.add((node, NS.targetLot, KG[a["lot_id"]]))
            if a.get("qa_approver_staff_id"):
                g.add((node, NS.approver, KG[a["qa_approver_staff_id"]]))
            if a.get("has_lab_evidence"):
                g.add((node, NS.hasEvidence, Literal(True)))
        elif tool == "escalate_ticket":
            g.add((node, RDF.type, NS.EscalateTicketAction))
            if a.get("target_staff_id"):
                g.add((node, NS.targetStaff, KG[a["target_staff_id"]]))
        elif tool == "send_clearance":
            g.add((node, RDF.type, NS.SendClearanceAction))
        elif tool == "dispatch_shipment":
            g.add((node, RDF.type, NS.DispatchShipmentAction))
        else:
            raise ValueError(f"no proposal class for tool {tool!r}")
        return node

    # ------------------------------------------------------------ questions for the graph
    def contracts_covering(self, account_id):
        """Own contract plus anything inherited from parents (deduced via the
        partOf o hasContract property chain)."""
        return sorted(short(o).replace("Contract_", "") for o in self.kg().objects(KG[account_id], NS.coveredBy))

    def parents(self, account_id):
        return sorted(short(o) for o in self.kg().objects(KG[account_id], NS.partOf))

    def is_a(self, node_id, cls):
        return (KG[node_id], RDF.type, NS[cls]) in self.kg()

    # ------------------------------------------------------------ layer 1
    def _load_labels(self):
        labels = []
        for concept in self.glossary.subjects(RDF.type, SKOS.Concept):
            pref = str(self.glossary.value(concept, SKOS.prefLabel))
            note = self.glossary.value(concept, SKOS.scopeNote)
            for alt in self.glossary.objects(concept, SKOS.altLabel):
                labels.append((str(alt).lower(), short(concept), pref, str(note) if note else None))
        return sorted(labels, key=lambda x: -len(x[0]))

    def resolve_terms(self, text):
        """Find glossary slang in a ticket. Longest label wins; one hit per concept."""
        text_l, hits, seen = text.lower(), [], set()
        for alt, concept, pref, note in self._labels:
            if concept in seen:
                continue
            if re.search(r"(?<![a-z])" + re.escape(alt) + r"(?![a-z])", text_l):
                seen.add(concept)
                hits.append({"matched": alt, "concept": concept, "prefLabel": pref,
                             "ambiguous": note is not None, "scopeNote": note})
        # a specific term makes its umbrella redundant only if it was said outright
        return hits

    def narrower(self, concept):
        return sorted(short(c) for c in self.glossary.subjects(SKOS.broader, GL[concept]))

    def disambiguate(self, concept, shipment=None, account=None, lot=None, product=None, verdict=None):
        """Narrow an umbrella term using the record, never the wording.
        Returns (narrow_concept, reason)."""
        if concept == "Hold":
            if lot and lot["lot_status"] in ("QUARANTINE", "RECALL"):
                return "QAQuarantineHold", f"{lot['lot_id']} is {lot['lot_status']} in WMS"
            if shipment and shipment["shipment_status"] == "HELD_QA":
                return "QAQuarantineHold", f"{shipment['shipment_id']} status is HELD_QA"
            if (account and account["account_status"] == "CREDIT_HOLD") or \
               (shipment and shipment["shipment_status"] == "HELD_FINANCE"):
                return "CreditHold", f"account status {account['account_status']}, shipment status {shipment['shipment_status']}"
            if shipment and shipment["shipment_status"] == "BLOCKED_COMPLIANCE":
                return None, "this is a compliance block, not one of the three hold types"
            return "CarrierCustomsHold", "no finance or QA hold on the record"
        if concept == "WriteOff":
            if lot and lot["lot_status"] == "RECALL":
                return "RecallRemediationCredit", f"{lot['lot_id']} is under recall"
            if shipment and shipment["subrogation_open"] == "true":
                return "CarrierSubrogation", f"carrier subrogation claim is open on {shipment['shipment_id']}"
            return "StandardCreditMemo", "no recall and no open carrier claim"
        if concept == "Excursion":
            m = {"WITHIN_BUDGET": "MinorExcursion", "QP_REQUIRED": "RegionalQPRequiredExcursion",
                 "TERMINAL_BREACH": "TerminalThermalBreach", "TELEMETRY_GAP": "TelemetryGap"}
            if verdict in m:
                return m[verdict], "classified from the sensor log (SOP-01 v3.2)"
            return None, "sensor log shows no excursion"
        if concept == "Reroute":
            if product and product["is_controlled"] == "True":
                return "ControlledSubstanceReroute", f"{product['product_id']} is a controlled product"
            return "StandardAddressCorrection", "product is not controlled"
        return None, "not an umbrella term"
