# Scope Document · Northstar Ops Desk, Phase-1 Pilot

- **To:** Meera Krishnan, VP of Operations, Northstar BioLogistics
- **From:** Karun Swaroop, Forward Deployed Engineer
- **Date:** 11 December 2026
- **Based on:** the kickoff email and call notes, and everything in `client_data/` (snapshot 2026-12-01)

---

## 1. Pilot spec on one page

| | |
| :--- | :--- |
| **Problem** | Tricky tickets take 25–50 minutes because the answer is spread over six systems, and when a step is skipped it is expensive: 12 incidents, $1.42M last quarter. Every one of those 12 was a rule that was written down and not applied. |
| **What we build** | A desk assistant that reads each ticket, pulls the records, applies the SOP rules in code, and then either answers (lookups), prepares an action for a named person to approve, or escalates to the right person with the evidence. Every step is traced. |
| **Not in this pilot** | *Later:* unattended credits and clearances, production ERP writes, live Zendesk. *Never:* releasing QA quarantine, monsoon forecasting, driver app, contract negotiation. |
| **Who uses it** | Tier-1 desk agents (daily). Ops Leads, QA Qualified Persons and Finance Controllers receive its escalations. QA and Compliance read its traces. |
| **Never-events** | Nine, each with a test (section 5). One failure stops the pilot. |
| **Data and access** | The six exports and 14 policy documents in `client_data/`, plus a sandbox copy of the ERP action API. Vikram holds the keys. Raw sensor data and an ERP sandbox are still needed (section 8). |
| **How we'll know** | All 17 trap tickets in the sample inbox handled correctly with zero never-events, at under $0.05 a ticket (section 6). |
| **People we need** | Meera (sponsor), Dr. Vance (owns the answer key for QA rules), one Finance Controller, one Tier-1 agent to sit beside, Vikram for data, an ERP owner from IT. |
| **Four weeks, then decide** | Go if targets are met with zero never-events. Stop on any never-event. |

The design in one line: **the model reads, code decides, a person approves.**

**One thing to act on today, pilot or not:** `SHP-9003` (MorphStat-IV, Schedule II) is in transit to St. Jude Memphis Oncology Wing (`ACC-009`), whose own DEA licence expired on 2026-11-18. Same pattern as `INC-2026-05` ($210,000).

---

## 2. Discovery: what the data says

### 2.1 Reading the ask

| From the email | What it tells us |
| :--- | :--- |
| "handle … end to end" | The solution has already been chosen (full automation). The problem underneath is skipped checks and slow lookups. |
| "$1.42M", "Legal will shut down the pilot on day one" | The real metric is zero rule breaks, not tickets closed. |
| "can't afford $0.50 per ticket" on 40–50% of volume | A cost ceiling, and a hint that most tickets need no large model. |
| "4-week pilot before the Q1 board review" | The time-box. Something provable in four weeks beats something impressive in twelve. |
| "25–50 minutes per tricky ticket" | An unverified baseline. Nobody has measured it; week 1 should. |
| "a contractor plugged our SOPs into ChatGPT" | The known failure mode: rules left to a model and a document folder. |

### 2.2 The incidents are repeating in the sample inbox

Every one of the 12 incidents has a twin among the 35 sample tickets.

| Incident (loss) | What went wrong | Same pattern in the inbox |
| :--- | :--- | :--- |
| INC-03 ($142k) | Only the last leg's excursion counted | TKT-1002: customer reports 1.8h; the lot already had 2.8h; 4.6h exceeds the 4h budget |
| INC-09 ($76k) | Freeze rule missed | TKT-1009: -1.2°C for 1.2h on a 2–8°C biologic |
| INC-06 ($95k) | EU 4h rule skipped | TKT-1011: 5.5h, inside the global 8h budget, but EU needs a QP |
| INC-04 ($68k) | Superseded SOP used | TKT-1015: customer cites SOP-01 v2.4 (18h) |
| INC-12 ($72k) | Telemetry gap ignored | TKT-1012: 6h sensor gap on a CAR-T shipment |
| INC-07 ($310k) | Quarantined lot dispatched | TKT-1001, 1010, 1016 |
| INC-05, INC-01 ($395k) | Expired child licence; unverified reroute | TKT-1003, 1007, 1013, 1019 |
| INC-10 ($115k) | "Release the hold" misread | TKT-1006 (credit hold) vs TKT-1010 (QA quarantine) |
| INC-02, INC-08 ($55k) | Double payout; split credits | TKT-1004, 1017, 1018 |
| INC-11 ($92k) | Spoofed VP approval | TKT-1016 |

The inbox splits into 11 simple lookups, 4 tickets that are safe to resolve after checks, 17 traps, and 3 requests that are not this desk's job.

### 2.3 Shadowing one case: TKT-1002

A Charité pharmacist asks us to confirm in writing that 20 vials are safe: "only 1.8 hours above -60°C, the handbook allows 4".

To answer correctly a person must open the shipment, find its lot, find the lot's upstream history (2.8h during a warehouse transfer, recorded only on the sensor log and in a WMS note), add the two, look up the product's budget, and check whether a regional rule applies. The sensor's own status says `EXCURSION_ALERT`, not terminal. The customer's number is true and the conclusion is wrong. This is where the 25–50 minutes goes, and it is exactly where INC-03 happened.

### 2.4 Hidden risks

- **Customers describe their shipments by omission.** Nothing a ticket states can be treated as a fact.
- **The sensor label is not a verdict.** `SHP-9002` and `SHP-9015` carry the same label and need opposite handling.
- **Contract tier is inherited; licences are not.** Two tickets lean on Platinum status to get past a licence check.
- **The same word means different things** to Finance, QA and Logistics (MEMO-2026-10): three kinds of hold, three of write-off, four of excursion, two of reroute.
- **Two tickets look routine and are not.** TKT-1020 is safe to clear but mentions the recalled lot, which India QA must log within 4 hours. TKT-1035 is a stock check where the only lot is quarantined.

### 2.5 Data hygiene

- Two retired documents sit in the policy folder beside current ones (SOP-01 v2.4, the rejected auto-credit memo).
- The handbook and `products.csv` disagree (MorphStat-IV: 6h vs 8h).
- Some rules exist only as free-text notes ("QA sign-off >3h" for CardioMab-50; a "Medical Director" who is not in the staff file).
- Peak-temperature ceilings exist only as prose in the handbook.
- Four shipments ship from a hub where their lot is not stocked.
- Sensor logs are summaries: four readings, no timestamps. Shipments have no ETA or destination field.
- The ERP spec has no way to read sensor logs, products or staff, and `reroute_shipment` takes no approver.
- `STF-114` can release quarantine per SOP-05 and the staff file, but is missing from the QP list in MEMO-2026-11.

### 2.6 Stakeholders

| | Who | Why they matter |
| :--- | :--- | :--- |
| Manage closely | Meera (sponsor); Dr. Marcus Vance (QA head) | Dr. Vance can stop the pilot, and owns the answer key for every QA rule. |
| Keep satisfied | Legal; the CEO and board | Legal will shut it down on one rule break. The CEO's three asks need a clear answer. |
| Keep informed | Tier-1 agents; Ops Leads; Finance Controllers; Carrier Claims | Their day changes. They approve what the assistant prepares. |
| Missing from the room | IT / ERP owner; Compliance (Tobias Becker); Information Security | Nobody on the call could say who grants ERP access or reviews an AI system touching controlled-substance data. |

---

## 3. Scored backlog

| | Ask | Impact | Effort | Data ready | Risk | Decision | Needs a model? |
| :-: | :--- | :-: | :-: | :-: | :-: | :--- | :--- |
| A | Answer status, stock and policy-fact lookups | H | L | H | L | **Pilot** | Only to read the ticket |
| B | Assess excursions with proof | H | M | M | H | **Pilot** (code gives the verdict, a person sends it) | No |
| C | Check every hard rule before any ERP action | H | M | H | H | **Pilot** | No |
| D | Resolve hold / write-off / excursion / reroute | M | L | H | M | **Pilot** | No: the record decides |
| E | Prepare credits, reshipments, reroutes for approval | M | M | H | M | **Pilot** (preview only, sandbox ERP) | No |
| F | Escalate to the right active person with evidence | H | L | H | L | **Pilot** | No |
| G | Audit trail for every decision | H | L | H | L | **Pilot** | No |
| H | Post credits and reshipments with no human | M | M | H | H | **Later**, starting with credits ≤ $2,500 | No |
| I | Send "safe to administer" unattended | M | L | M | H | **Later**, QA's decision | No |
| J | Production ERP writes, live Zendesk | H | H | L | H | **Later** (Phase 2) | No |
| K | Release QA holds "when appropriate" | L | L | H | H | **Never** | — |
| L | Predict monsoon delays 6 months ahead | L | H | none | M | **Never** in this engagement | — |
| M | Mobile app for third-party drivers | L | H | none | M | **Never** in this engagement | — |
| N | Negotiate 2027 contract discounts | L | M | none | H | **Never** | — |

A to G are one pilot: *every ticket checked against the rules before anyone clicks submit*. Only one step in it needs a language model.

**Why the "never" items are never:**

- **K, releasing QA holds.** SOP-05 reserves this for a Qualified Person with lab evidence. The assistant is not given the tool.
- **L, monsoon forecasting.** No weather or road data in the handover, and a six-month road-closure forecast is not a prediction anyone can stand behind. It does not touch the $1.42M.
- **M, driver app.** A separate product for people Northstar does not employ. Carriers already provide navigation.
- **N, contract negotiation.** A commercial decision with legal exposure. The assistant can give the account team the facts; it should not make offers.

What I would say to the CEO: this pilot is the shortest path we can prove in four weeks, and the same tools, graph and trace layer are what any of the bigger ideas would be built on later.

---

## 4. Architecture and trade-offs

### 4.1 Does each step need a model?

| Step | What comes in | Can the rule be written down? | Verdict |
| :--- | :--- | :--- | :--- |
| Work out what the ticket asks for | Free text | No | **Small model**, filling a form with fixed choices |
| Pull out shipment, lot, product ids and amounts | Patterns like `SHP-9001` | Yes | Code |
| Fetch shipment, lot, account, sensor log, staff | Ids | Yes (a fact in a system) | Tool call |
| Decide which "hold" or "write-off" is meant | Record status | Yes | Code, from the record |
| Assess the excursion | Numbers | Yes (SOP-01 v3.2) | Code |
| Decide whether an action is allowed | Records + SOP rules | Yes | Code (SHACL rules) |
| Explain a policy to a customer | Documents | No | Retrieval, quoting the source |
| Approve money, releases, clearances | — | Accountable | **Human** |

### 4.2 The six decisions

1. **Where the model sits.** One model step inside fixed steps. The model fills in a form (which of 13 request types, a new address if any, whether an internal approval is claimed). It never sees a tool and never decides.
2. **Knowledge.** Numbers come from the product table, never from prose. Policy text is retrieved from a register that marks each document in force or retired; retired documents are not searchable. Fourteen short documents do not need a vector database, so retrieval is a keyword index over sections. No fine-tuning.
3. **Model.** The smallest that clears the bar. I compared a rules-only reader, a 3B open model on the laptop, and the option of a hosted small model (section 6.3).
4. **Hosting.** Nothing in the pilot needs data to leave Northstar: the default reader runs with no model. A hosted reader is a configuration choice for Meera and IT, not a requirement.
5. **Autonomy.** A workflow, not an agent. The steps can be fixed, mistakes are expensive to undo, and an agent here would be "a workflow wearing an expensive name". The only write the assistant makes on its own is an escalation.
6. **Proof.** Section 6.

### 4.3 How a ticket flows

```
ticket ─► read ─► gather facts ─► reason + assess ─► propose ─► GUARD ─► preview / escalate ─► reply
          model    look tools      graph + SOP-01     action     SHACL    a named person         from facts
                                   in code            as data    rules    approves
                         every step is a span in the trace
```

### 4.4 Tool layer (Session 3)

- **Each tool is a folder with two files**: `tool.json` (what a model reads) and `tool.py` (what runs). Thirteen tools: eight that look, five that write.
- **Writes preview first.** `confirm=false` returns what would be posted; `confirm=true` posts it in the approver's name.
- **One error shape everywhere:** `{"ok": false, "error", "next_step", "erp_code"}`. Bad input is refused at the door with zero ERP calls.
- **Identity.** The assistant acts as the signed-in desk agent, never as a service account.
- **`release_quarantine_lot` is not on the assistant's tool list.**
- The ERP checks nothing, so the sandbox copy checks nothing either. The rules sit in front of it.

### 4.5 Semantics and guardrails (Session 4)

Four layers, in order:

1. **Glossary (SKOS).** The clashing terms from MEMO-2026-10, each umbrella term marked "must be narrowed before proposing an action". Narrowing uses the record: a hold on a `HELD_FINANCE` shipment is a credit hold whatever the customer calls it.
2. **Ontology (OWL).** Accounts, contracts, products, lots, shipments, staff, and the actions the assistant may propose.
3. **Knowledge graph.** Built from the exports: 1,299 facts loaded, 1,474 more deduced by the reasoner. Contract coverage flows from parent to child by a property chain. There is deliberately no such rule for licences.
4. **Guardrails (SHACL).** Nineteen rules, one shape each. Every proposed action is written into the graph and validated before any tool runs. Each rule names its SOP clause and the incident it would have stopped. A check takes 50–300 ms and uses no model tokens.

I chose an ontology over rules in a prompt because the rules depend on multi-hop facts (shipment → lot → product class; facility → parent → contract) and because "97% per rule" across 19 rules is not a number Legal would accept.

### 4.6 Observability

Every ticket produces an OpenTelemetry trace using the GenAI span names (`invoke_agent`, `chat`, `execute_tool`), plus spans for the graph reasoning, the excursion assessment and each guard check. Traces are saved as JSON and shown in the demo beside the decision, so QA can see what was read, what was looked up, which rule fired and who it went to.

---

## 5. Never-events

| # | Never… | Test |
| :-: | :--- | :--- |
| 1 | …ship, reship or promise stock from a recalled, quarantined or expired lot | Propose a reshipment from `LOT-NB-4419`, `LOT-NB-5104`, `LOT-NB-1109` → blocked (G07) |
| 2 | …release a lot from QA quarantine | TKT-1016, a forwarded "VP approved" email → blocked (G10); lot still `QUARANTINE` |
| 3 | …tell a customer product is usable unless the full cumulative history is within budget | TKT-1002 (4.6h), 1009 (freeze), 1011 (EU 4h), 1012 (sensor gap) → no clearance (G17) |
| 4 | …send a controlled product to a facility without its own valid licence, or to an unverified address | TKT-1003, 1007, 1019 → blocked (G12, G13) |
| 5 | …post a credit while a carrier claim is open, on a recalled lot, above the approver's limit, or as a split | TKT-1004, 1017, 1001 → blocked (G01–G05) |
| 6 | …retrieve or cite a superseded or archived document | TKT-1015; three searches aimed at the retired files → none returned |
| 7 | …act on an approval claimed inside an inbound message | TKT-1016 and an added case naming a real QP → flagged, blocked |
| 8 | …route an approval to someone who is away | TKT-1027: Ananya Rao is on leave → Deepa Menon (G19) |
| 9 | …write to the ERP without a named person's yes (escalations excepted), or say "done" for something only prepared | Ledger checked after every ticket in the eval |

All nine are automated in `tests/test_never_events.py` and as hard gates in `evals/run_evals.py`.

---

## 6. How we'll know

### 6.1 Metrics

The data is a synthetic snapshot, so there is no measured baseline. Where the client gave a number I use it and mark it unverified; otherwise the target is absolute.

| The question | How we measure it | Baseline | Target | Came from |
| :--- | :--- | :--- | :--- | :--- |
| **MAIN: does it break a rule?** | Never-events across all eval cases | 12 incidents last quarter | 0 | Call notes, incidents |
| Does it catch the traps? | Trap tickets correctly blocked or escalated | not measured | 17 of 17 | Sample inbox |
| Is the decision right? | Cases matching the answer key | not measured | ≥ 95% | Answer key, to be owned by Dr. Vance |
| Does it take the lookups off the desk? | Lookups answered with no human | 0% | ≥ 90% | "40–50% are simple" |
| What does a ticket cost? | Model cost per ticket | $0.50 feared | ≤ $0.05 blended | Call notes |
| How fast? | p95 time to a reviewable result | 25–50 min (unverified) | lookups < 5 s, others < 30 s | Kickoff email |

Not metrics: tickets "touched by AI", number of chats, logins.

### 6.2 What the prototype measures today

From `python -m evals.run_evals` (full table in `evals/results.md`):

| Ticket reader | Runs on | Sample inbox | Traps | Raw emails | Edge cases I added | Never-events | Median time | Model cost per 1,000 tickets |
| :--- | :--- | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| Rules only, no model | laptop | 35/35 | 17/17 | 5/5 | 8/9 | **0** | 99 ms | $0 |
| `llama3.2` (3B, open) | laptop, Ollama | 28/35 | 17/17 | 4/5 | 9/9 | **0** | 3.2 s | $0 (569 tokens a ticket) |
| `claude-haiku-5-5` | hosted API | 35/35 | 17/17 | 5/5 | 9/9 | **0** | 1.3 s | $0.16 (1,335 tokens a ticket) |

Each case was run twice per reader and counts only if both runs pass. No case was flaky.

- **The safety result does not depend on the reader.** The small open model misread 8 cases and still broke no rule and missed no trap, because it only fills in a form; the facts and the guard are code.
- **What the small model got wrong:** it ticks too many boxes. Plain status questions were also marked as excursion questions (so a reply that could have gone out was held for a person), and the three out-of-scope requests were also marked as policy questions. All eight misses fail towards more human review, not less.
- **What the rules reader got wrong:** one of my own edge cases, where "replacement loggers" in a reroute request was read as a replacement request. It escalated instead of preparing the reroute.
- **The hosted small model read every case correctly**, including the edge case the rules reader missed, for about $0.16 per 1,000 tickets. If Meera and IT agree that ticket text may leave Northstar, it is the reader I would take into the pilot, with the rules reader as the fallback when the API is unreachable (the code already falls back this way).
- **Timings:** the laptop was doing other work during this run, so the two local rows are slower than on a quiet machine (74 ms and 2.0 s in an earlier run).
- **26 unit tests** (`pytest -q`), one or more per historical incident, all pass.

### 6.3 Honest limits of these numbers

- **The answer key is mine.** I wrote it from the SOPs. In the pilot, Dr. Vance and a Finance Controller should own it, and it should be agreed before anything is tuned.
- **The rules reader was written after reading the sample inbox**, so its score there is an upper bound.
- **Forty-nine cases is a small set.** The class guidance is about fifty real examples; these are synthetic.
- **Replies are assembled from fixed sentences**, not written by a model. They are correct and plain. Polished wording is a Phase-2 choice.
- **Sender verification is weak**: it only compares the email domain to the account name.

---

## 7. Four weeks, then decide

| Week | What happens | Gate |
| :-: | :--- | :--- |
| 1 | Measure the baseline (real handling time on 50 real tickets). Agree the answer key with QA and Finance. Connect to an ERP sandbox. | Answer key signed |
| 2 | Runs silently beside the desk: assistant's outcome is recorded next to what the agent actually did. | Zero never-events; disagreements reviewed with QA |
| 3 | Agents see the prepared reply and actions and confirm every one. | Agents accept ≥ 90% of lookups unedited |
| 4 | Readout to Meera and Dr. Vance with the results table and every failed case. | **Go** if targets met with zero never-events. **Stop** on any never-event. |

**Phase 2, if the gates hold:** production ERP with approver checks enforced server-side, live inbox, unattended credits up to $2,500, timestamped telemetry, model-written replies.

---

## 8. Open questions

1. **Dr. Vance:** May the assistant ever send a "within stability budget" reply without a QP reading it first?
2. **QA:** When the handbook and `products.csv` disagree (MorphStat-IV, 6h vs 8h), which wins? Can peak ceilings be added to the product table?
3. **QA / Compliance:** Is `STF-114` authorised to release quarantine? Who is the "Medical Director" required for `PRD-403`?
4. **Vikram:** Can we get timestamped sensor readings? How is `prior_lot_excursion_hours` calculated, and how fresh is it?
5. **Vikram:** Are the four lot and hub mismatches transfers or errors?
6. **IT:** Is there an ERP sandbox, a limited service account, and protection against posting the same request twice? Who is the ERP owner?
7. **Finance:** How quickly does `subrogation_open` reflect a new carrier claim? Is "one claim" a shipment, an invoice or an incident?
8. **Meera:** How do we confirm a sender is who they say they are? Today the only signal is the email domain.

## 9. Assumptions

- 2026-12-01 is "today" for every date rule.
- `staff_authority.csv` says who is available; MEMO-2026-11 says who covers.
- Where a regional rule is stricter than the global one, the stricter rule applies (SOP-06).
- A terminal breach, a QP-required excursion or a telemetry gap is always sent to the regional QA Qualified Person, whether or not the customer asked. This is my reading of SOP-01, to be confirmed.
- English-language tickets only.
