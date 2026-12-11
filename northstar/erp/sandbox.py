"""Local stand-in for Northstar's ERP/WMS action API.

Mirrors legacy_erp_api_spec.json. Like the real one it checks almost nothing:
if you ask it to credit a recalled lot it will. That is deliberate - the rule
layer has to live in front of it, not inside it.
"""
import csv
import json
from copy import deepcopy

from northstar.config import EXPORTS


def _rows(name, key):
    with open(EXPORTS / name, newline="") as f:
        return {r[key]: r for r in csv.DictReader(f)}


class ERPError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Sandbox:
    def __init__(self):
        self.reset()

    def reset(self):
        self.shipments = _rows("shipments.csv", "shipment_id")
        self.accounts = _rows("accounts.csv", "account_id")
        self.lots = _rows("inventory_lots.csv", "lot_id")
        self.products = _rows("products.csv", "product_id")
        self.staff = _rows("staff_authority.csv", "staff_id")
        with open(EXPORTS / "temperature_logs.json") as f:
            self.sensor_logs = {l["sensor_log_id"]: l for l in json.load(f)}
        with open(EXPORTS / "regulatory_rules.json") as f:
            self.regulations = json.load(f)["jurisdictions"]
        self.ledger = []          # every write, in order
        self.version = 0          # bumped on each write so caches know to rebuild

    # ---- reads that exist in the legacy spec -------------------------------
    def lookup_shipment(self, shipment_id):
        return deepcopy(self._get(self.shipments, shipment_id, "E-SHP-404", "shipment"))

    def lookup_account(self, account_id):
        return deepcopy(self._get(self.accounts, account_id, "E-ACC-404", "account"))

    def lookup_inventory_lot(self, lot_id_or_product_id, hub=None):
        key = lot_id_or_product_id
        if key in self.lots:
            found = [self.lots[key]]
        else:
            found = [l for l in self.lots.values() if l["product_id"] == key]
        if hub:
            found = [l for l in found if l["hub"] == hub]
        return deepcopy(found)

    # ---- reads the spec is missing (we need them; raised with IT) ----------
    def lookup_product(self, product_id):
        return deepcopy(self._get(self.products, product_id, "E-PRD-404", "product"))

    def lookup_sensor_log(self, sensor_log_id):
        return deepcopy(self._get(self.sensor_logs, sensor_log_id, "E-SNS-404", "sensor log"))

    def lookup_staff(self, staff_id):
        return deepcopy(self._get(self.staff, staff_id, "E-STF-404", "staff member"))

    # ---- writes -------------------------------------------------------------
    def issue_credit_memo(self, shipment_id, account_id, amount_usd, reason_code,
                          approver_staff_id, secondary_approver_staff_id=None):
        self._get(self.shipments, shipment_id, "E-SHP-404", "shipment")
        return self._post("issue_credit_memo", "CM", locals())

    def create_reshipment(self, original_shipment_id, account_id, product_id, lot_id,
                          quantity, ship_to_address, expedite=False):
        lot = self._get(self.lots, lot_id, "E-LOT-404", "lot")
        lot["usable_qty"] = str(int(lot["usable_qty"]) - int(quantity))   # can go negative. yes, really.
        return self._post("create_reshipment", "RS", locals())

    def reroute_shipment(self, shipment_id, new_ship_to_address, requested_by):
        shp = self._get(self.shipments, shipment_id, "E-SHP-404", "shipment")
        shp["rerouted_to"] = new_ship_to_address
        return self._post("reroute_shipment", "RR", locals())

    def release_quarantine_lot(self, lot_id, qa_approver_staff_id, justification):
        lot = self._get(self.lots, lot_id, "E-LOT-404", "lot")
        lot["lot_status"] = "RELEASED"
        lot["usable_qty"] = lot["quarantined_or_blocked_qty"]
        lot["quarantined_or_blocked_qty"] = "0"
        return self._post("release_quarantine_lot", "QR", locals())

    def escalate_ticket(self, ticket_id, target_queue, priority, summary, evidence_refs=None):
        return self._post("escalate_ticket", "ESC", locals())

    # ---- helpers ------------------------------------------------------------
    def posted(self, endpoint):
        return [e for e in self.ledger if e["endpoint"] == endpoint]

    def _post(self, endpoint, prefix, params):
        params = {k: v for k, v in params.items() if k not in ("self", "lot", "shp")}
        ref = f"{prefix}-{len(self.ledger) + 1:04d}"
        self.ledger.append({"ref": ref, "endpoint": endpoint, "params": params})
        self.version += 1
        return {"rc": "S", "ref": ref}

    @staticmethod
    def _get(table, key, code, what):
        if key not in table:
            raise ERPError(code, f"No {what} with id {key!r}")
        return table[key]
