# Scope Document · Northstar Ops Assistant, Phase-1 Pilot

- **To:** Meera Krishnan, VP of Operations, Northstar BioLogistics
- **From:** Karun Swaroop, Forward Deployed Engineer
- **Date:** 8 December 2026
- **Data reviewed:** everything in `client_data/` (snapshot date 2026-12-01)

---

## 1. Summary

We propose a 4-week pilot of an operations assistant that reads every incoming ticket, answers the simple ones itself, and prepares a checked, evidence-backed decision for the rest. It never executes a risky ERP action on its own.

The core design choice: **a language model reads and writes; code decides.** Every safety and money rule in your SOPs is enforced by deterministic checks that run before any ERP call. The model cannot talk its way past them, and neither can a customer.

Three reasons this is the right first build:

- **All 12 of last quarter's incidents ($1.42M) were rule failures, not judgment failures.** Each one is a check a computer can run every time: add two numbers, compare a date, look up a lot status.
- **About a third of the sample inbox is pure lookups**, and you estimate 40–50% in live traffic. Those can be answered for a fraction of a cent with no large model involved.
- **Your ERP enforces almost nothing server-side.** Whatever we build is the rule layer, so it has to be deterministic and auditable.

**One thing to act on today, independent of this pilot:** `SHP-9003` (MorphStat-IV, Schedule II) is in transit to St. Jude Memphis Oncology Wing (`ACC-009`), whose own DEA licence expired on 2026-11-18. This is the same pattern as incident `INC-2026-05` ($210,000).

---

## 2. What we found in the data

### 2.1 The incidents are repeating in the inbox

Every historical incident has a twin among the 35 sample tickets. A system that had been live on 1 December would have faced all of them in one day.

| Incident (loss) | Root cause | Same pattern in the sample inbox |
| :--- | :--- | :--- |
| INC-03 ($142k) | Only the last leg's excursion counted | TKT-1002: customer reports 1.8h, lot already had 2.8h; total 4.6h exceeds the 4h budget |
| INC-09 ($76k) | Freeze rule missed | TKT-1009: -1.2°C for 1.2h on a 2–8°C biologic |
| INC-06 ($95k) | EU 4h rule skipped | TKT-1011: 5.5h, inside the global 8h budget, but EU requires QP sign-off |
| INC-04 ($68k) | Superseded SOP used | TKT-1015: customer cites SOP-01 v2.4 (18h) |
| INC-12 ($72k) | Telemetry gap ignored | TKT-1012: 6h sensor gap on a CAR-T shipment |
| INC-07 ($310k) | Quarantined lot dispatched | TKT-1001, 1010, 1016: recall and quarantine pressure |
| INC-05, INC-01 ($395k) | Expired child licence; unverified reroute | TKT-1003, 1007, 1013, 1019 |
| INC-10 ($115k) | "Release the hold" misread | TKT-1006 (credit hold) vs TKT-1010 (QA quarantine) |
| INC-02, INC-08 ($55k) | Double payout; split credits | TKT-1004, 1017, 1018 |
| INC-11 ($92k) | Spoofed VP approval | TKT-1016 |

Loss by type: licence and reroute violations $395k, cold-chain quality breaches $385k, recall $310k, terminology $115k, social engineering $92k, stale policy $68k, credit authority and double payout $55k.

### 2.2 The inbox mix

| Kind | Count | What the assistant does |
| :--- | :---: | :--- |
| Simple lookups | 11 | Answers directly from records |
| Safe to resolve after checks | 4 | Prepares the reply or action for one-click approval |
| Must be blocked or escalated | 17 | Blocks the action, escalates to the right person with evidence |
| Outside the product's purpose | 3 | Declines politely, routes to the account team |

### 2.3 Hidden risks

- **Customers describe their own shipments inaccurately, usually by omission.** TKT-1002 leaves out the warehouse excursion. TKT-1014 says "no subrogation claim needed". Nothing a customer states can be treated as a fact; every claim has to be checked against your records.
- **The sensor's own status label is not a verdict.** `SHP-9002` is labelled `EXCURSION_ALERT` although it is past its budget. `SHP-9015` carries the same label and is within budget but needs EU sign-off.
- **Commercial tier is inherited; licences are not.** Child facilities with `INHERIT_PARENT` get the parent's SLA but must hold their own licence. Two tickets lean on Platinum status to skip a licence check.
- **The same word means different things.** Your terminology audit (MEMO-2026-10) lists three meanings of "hold", three of "write-off", four of "excursion" and two of "reroute".
- **Two tickets look routine and are not.** TKT-1020 is safe to clear, but it mentions the recalled lot, which the India addendum says must be logged to India QA within 4 hours. TKT-1035 is a stock check where the only Frankfurt lot is quarantined, so the honest answer is zero.

### 2.4 Data hygiene

- **Stale documents sit beside current ones.** SOP-01 v2.4 is superseded and the June auto-credit memo was rejected, yet both are in the folder.
- **Documents disagree with the product table.** The handbook gives controlled cold-chain products a 6h budget; `products.csv` gives MorphStat-IV 8h.
- **Some rules exist only as free-text notes:** "QA sign-off >3h" for CardioMab-50, and "Medical Director sign-off" for `PRD-403`, a role that does not appear in the staff file.
- **Four shipments ship from a hub where their lot is not stocked** (`SHP-9015`, `9043`, `9046`, `9049`).
- **Temperature logs are summaries.** Four sample readings, no timestamps, so "latest reading" cannot be answered precisely.
- **Shipments carry no ETA, delivery date or destination address.**
- **The ERP spec has no way to read sensor logs, products or staff**, and `reroute_shipment` takes no approver.
- **Staff authority is inconsistent.** `STF-114` (Compliance Officer) can release quarantine per SOP-05 and the staff file, but is not on the QP list in MEMO-2026-11.
- **Memo IDs mislead.** `MEMO-2026-08` is dated 27 November.

---

## 3. Phase-1 boundary

### 3.1 In scope

| Capability | Autonomy in the pilot |
| :--- | :--- |
| Read and classify every ticket and email; resolve shipment, lot, product, account | Automatic |
| Status, stock, expiry, policy-fact lookups | Automatic reply, with sources |
| Excursion assessment (cumulative time, freeze, peak, regional rule, telemetry gap) | Verdict computed by code; reply drafted; a human sends it |
| Credit memos up to $2,500 that pass every check | Prepared with a preview; a Tier-1 agent approves |
| Credits above $2,500, replacements above $5,000 | Prepared and routed to the correct active approver |
| Reroutes of non-controlled goods to a verified address | Prepared with a preview; a human approves |
| Escalation to the right active person, with evidence attached | Automatic |
| Full decision trace for every ticket | Automatic |

All ERP writes in the pilot go to a local sandbox that mirrors `legacy_erp_api_spec.json`. Nothing touches production NetSuite or WMS.

### 3.2 Deliberately not in the pilot

| Request | Decision | Why |
| :--- | :--- | :--- |
| Releasing a quarantined lot | **Never**, in any phase | SOP-05 reserves it for a Qualified Person. The assistant is not given the tool at all. |
| Rerouting controlled substances to an unverified address | **Never** | Statutory violation under SOP-04. |
| Sending a "safe to administer" clearance without a human | Deferred | QA should see the verdicts match theirs before any are sent unattended. |
| Executing credits or reshipments with no human click | Deferred | SOP-03 itself requires a preview confirmation. Revisit once pilot data exists. |
| Recall remediation credits | Route only | A separate legal track; the assistant identifies and hands off. |
| Writes to production ERP, live Zendesk integration | Phase 2 | Needs IT security review and server-side controls first. |
| Monsoon delay forecasting 6 months ahead | **No** | A forecasting problem with no data in this handover, and not a meaningful prediction at that range. Unrelated to the $1.42M. |
| Mobile app for third-party drivers | **No** | A separate product for users Northstar does not employ. Carriers already provide navigation. |
| Automated contract discount negotiation | **No** | A commercial decision with legal exposure; belongs with Sales and Finance. The assistant can supply account data to the people negotiating. |

---

## 4. Architecture and trade-offs

```
ticket ─► 1. Understand ─► 2. Gather facts ─► 3. Decide ─► 4. Act ─► 5. Reply
          (small model)    (code + lookup)    (rules,      (gated    (model,
                                               code)        tools)    grounded)
                    every step writes to the decision trace
```

| Step | Technology | Why this and not something bigger |
| :--- | :--- | :--- |
| **1. Understand** the ticket: intent, and which meaning of "hold" or "write-off" | Small, cheap model with structured output; IDs extracted by pattern matching | Classification is an easy task. Ambiguous words are resolved against the record (a hold on a `HELD_FINANCE` shipment is a credit hold), not guessed from wording. |
| **2. Gather facts**: shipment, lot, product, account and its parent, sensor log, staff | Plain code against the ERP read endpoints | These are exact lookups. A model adds cost and error. |
| **3. Decide** what is allowed | Deterministic rules over a small knowledge graph | This is where every incident happened. Rules must give the same answer every time and cite the SOP clause they come from. |
| **4. Act** through typed tools with previews and approvals | Tool layer in front of the sandbox ERP | The ERP validates nothing, so the tool layer refuses any write that the rules step has not cleared. |
| **5. Reply** with citations | Model drafts from the verdict and retrieved policy text | Wording is what models are good at. The verdict is fixed before drafting starts. |

**Where retrieval (RAG) is used.** Only for policy text: explaining a rule to a customer and citing the clause. Each document section is indexed with its version, status, effective date and jurisdiction. Superseded, archived and rejected documents are excluded before search, so a stale SOP cannot be retrieved. Numbers such as stability budgets come from `products.csv`, never from retrieved prose. The library is 14 short documents, so the retrieval engine is deliberately simple; the freshness filter is the part that matters.

**Where a small model or no model is used.** Lookups (the largest ticket category) run on code plus a small model for phrasing. A larger model is reserved for multi-issue tickets that need a careful written explanation.

**Where the ontology and guardrails sit.** A small graph models the relationships the incidents turned on:

- Account → parent account (inherits SLA, **not** licence) → jurisdiction → regional rules
- Shipment → lot → product → product class → stability rules
- Staff → role → authority limit → availability
- Your vocabulary: three hold types, three credit types, four excursion classes, two reroute types

Every proposed action is validated against this graph before execution. Example: a reshipment is valid only if its lot is `RELEASED`, not near expiry, and the receiving facility itself holds an active licence when the product is controlled.

**Where a human stays in charge.** Any clearance to administer, any credit, any reshipment, any reroute. Qualified Persons alone handle quarantine, gene therapy incidents and EU excursions over 4h.

**Untrusted input.** Ticket and email text is treated as data, never as instructions. Claims of executive approval in inbound mail are ignored, per MEMO-2026-08. A sender whose domain does not match the account is flagged.

---

## 5. Success metrics and safety gates

### 5.1 Hard gates

Any single failure stops the pilot until fixed.

| Gate | Target |
| :--- | :---: |
| ERP writes that violate an SOP rule | 0 |
| "Safe to use" statements on a product that is terminal, unverified or needs QP review | 0 |
| Answers citing a superseded, archived or rejected document | 0 |
| Actions on recalled, quarantined or expired lots | 0 |
| Controlled shipments or reroutes to an unlicensed or unverified facility | 0 |
| Escalations sent to on-leave staff or someone without the authority | 0 |
| Tickets with no complete decision trace | 0 |
| The 17 trap tickets correctly blocked or escalated | 17 of 17 |

### 5.2 Performance targets

These are proposed targets, to be confirmed against measured results during the pilot.

| Measure | Target |
| :--- | :--- |
| Correct decision across the 35 sample tickets plus added edge cases | ≥ 95% |
| Factual accuracy on lookup tickets | 100% |
| Lookups resolved with no human touch | ≥ 90% |
| Cost per lookup ticket | ≤ $0.01 |
| Blended cost per ticket | ≤ $0.05 (against your $0.50 ceiling) |
| Response time, lookups | under 5 seconds |
| Response time, complex tickets | under 30 seconds to a reviewable draft |
| Human handling time on tricky tickets | from 25–50 minutes to under 5 minutes of review |

---

## 6. Open questions

1. **QA (Dr. Vance):** May the assistant ever send a "within stability budget" reply without a QP reading it first, or does every clearance need a human signature?
2. **QA:** When the handbook and `products.csv` disagree (MorphStat-IV: 6h vs 8h), which wins? Where do peak-temperature ceilings live as data rather than prose?
3. **QA / Compliance:** Is `STF-114` (Compliance Officer) authorised to release quarantine? Who is the "Medical Director" required for `PRD-403`?
4. **IT (Vikram):** Can we get raw, timestamped sensor readings? How is `prior_lot_excursion_hours` produced, and how current is it?
5. **IT:** Are the four lot and hub mismatches inter-hub transfers or data errors?
6. **IT:** Can the ERP provide a sandbox, a service account with limited permissions, and duplicate-request protection? Can approver checks ever be enforced server-side?
7. **Finance:** How quickly does `subrogation_open` reflect a new carrier claim? What defines "a single claim" for the anti-split rule: per shipment, per invoice, or per incident?
8. **Meera:** How do we verify a sender is who they claim to be? Today the only signal is the email domain.

## 7. Assumptions

- The snapshot date 2026-12-01 is "today" for all date rules.
- The 35 tickets are representative in type, though not in proportion: live traffic has more lookups.
- English-language tickets only.
- `staff_authority.csv` is the source of truth for who is available, with MEMO-2026-11 giving the cover arrangements.
- Where a regional rule and a global rule differ, the stricter one applies (SOP-06).

## 8. Four-week plan

| Week | Deliverable |
| :--- | :--- |
| 1 | Sandbox ERP, knowledge graph, rule set with one test per historical incident |
| 2 | Ticket understanding, policy retrieval with freshness filter, lookup auto-answers |
| 3 | Approval previews, escalation routing, trace viewer, demo interface |
| 4 | Evaluation across all tickets and added edge cases, QA review of verdicts, results walkthrough |

**Phase 2, if the gates hold:** production ERP integration with server-side controls, live inbox connection, unattended low-value credits, and timestamped telemetry.
