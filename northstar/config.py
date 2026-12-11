from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "client_data"
EXPORTS = DATA / "structured_exports"
POLICIES = DATA / "policies_and_sops"
TICKETS = DATA / "incoming_tickets"
TRACES = ROOT / "traces"

# Vikram's handover note: every export is a snapshot as of this date, and the
# SOPs hard-code it too. Everything date-based is measured from here.
TODAY = date(2026, 12, 1)
MIN_SHELF_LIFE = timedelta(days=30)        # SOP-02 s1.2

# SOP-03 v4.0 s1
TIER1_CREDIT_LIMIT = 2500
OPS_LEAD_CREDIT_LIMIT = 15000
# SOP-02 v2.1 s2
RESHIP_CONFIRM_ABOVE = 5000

# Peak ceilings only exist as prose in the stability handbook, so they are typed
# in here by hand. Controlled and gene-therapy products are "product-specific"
# in the handbook with no number given - open question for QA.
PEAK_CEILING_C = {
    "Biologic": 15.0,
    "mRNA_ultracold": -50.0,
    "mRNA_frozen": -10.0,
    "Diagnostics_ambient": 35.0,
    "Diagnostics_chilled": 20.0,
}
PEAK_CEILING_OVERRIDE_C = {"PRD-106": 20.0}
EU_QP_GATE_HOURS = 4.0                      # SOP-06 v1.8 s2

AGENT_NAME = "Northstar Ops Desk"
