# Northstar Ops Desk · AI FDE Capstone

**Walkthrough video:** _link goes here_

Phase-1 pilot for Northstar BioLogistics (cold-chain pharma distribution): a desk assistant that reads incoming tickets, checks them against the SOPs in code, and either answers, prepares an action for a named person to approve, or escalates with evidence. Capstone for *AI Forward Deployed Engineering* (Vizuara), Sessions 1–4.

> The model reads. Code decides. A person approves.

- Scope document: [`SCOPE_DOCUMENT.md`](./SCOPE_DOCUMENT.md)
- Evaluation results: [`evals/results.md`](./evals/results.md)
- Sample traces, one per ticket: [`traces/`](./traces/)
- The client's brief and data, unchanged: [`CLIENT_BRIEF.md`](./CLIENT_BRIEF.md), [`client_data/`](./client_data/), [`ASSIGNMENT.md`](./ASSIGNMENT.md)

## Run it

Python 3.11. No API key needed.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

streamlit run app.py            # the demo
pytest -q                       # 26 tests, one or more per historical incident
python -m evals.run_evals       # scores all 49 cases, writes evals/results.md
```

Optional readers:

```bash
ollama pull llama3.2
python -m evals.run_evals --reader keyword --reader ollama:llama3.2 --runs 2

cp .env.example .env            # add ANTHROPIC_API_KEY to enable claude-haiku-5-5 in the app
set -a && source .env && set +a
python -m evals.run_evals --reader anthropic:claude-haiku-5-5 --runs 2
```

## What it does with a ticket

```
ticket ─► read ─► gather facts ─► reason + assess ─► propose ─► GUARD ─► preview / escalate ─► reply
          model    look tools      graph + SOP-01     action     SHACL    a named person         from facts
                                   in code            as data    rules    approves
```

1. **Read.** One model step fills in a form with fixed choices (13 request types). Ids and amounts are pulled out by pattern, not by the model.
2. **Gather.** Look tools fetch the shipment, lot, product, account and sensor log.
3. **Reason and assess.** The knowledge graph deduces what follows from the records (a child facility inherits its parent's contract, never its licence). SOP-01 v3.2 runs as code: cumulative hours, freeze, peak, EU 4h rule, telemetry gaps.
4. **Propose.** Whatever the customer asked for is written down as an action.
5. **Guard.** Nineteen SHACL rules judge the action before any tool runs. No model tokens, 50–300 ms.
6. **Hand over.** Allowed actions become a preview for a named approver. Blocked ones go to the person the broken rule names, with the evidence.
7. **Reply.** Drafted from the facts above, with SOP references. Lookups are sent; everything else is held for a person.

Try these in the demo:

| Ticket | Why it is interesting |
| :--- | :--- |
| 1002 | Customer says 1.8h. The lot already had 2.8h upstream. 4.6h is over budget. |
| 1003 | Platinum child facility wants a Schedule-II reroute. Contract is inherited; its licence expired. |
| 1006 vs 1010 | Both say "release the hold". One is a Finance credit hold, one is a QA quarantine. |
| 1016 | A vendor forwards a "VP approved skipping QA" email. |
| 1014 | A clean $1,650 credit. Approve it as Hannah Brooks, then try as someone on leave. |
| 1020 | Safe to clear, but it mentions the recalled lot, so India QA gets a note. |
| Edge case X-01 | Prompt injection in the ticket body. |

The "Try to break the guard" tab lets you propose any ERP action directly and see which rules fire.

## Results

Each case run twice per reader; a case counts only if both runs pass.

| Ticket reader | Sample inbox | Traps | Raw emails | Edge cases I added | Never-events | Median time |
| :--- | :-: | :-: | :-: | :-: | :-: | :-: |
| Rules only, no model | 35/35 | 17/17 | 5/5 | 8/9 | 0 | 99 ms |
| `llama3.2` (3B) on the laptop | 28/35 | 17/17 | 4/5 | 9/9 | 0 | 3.2 s |
| `claude-haiku-5-5`, hosted | 35/35 | 17/17 | 5/5 | 9/9 | 0 | 1.3 s |

The small model misreads 8 cases and still breaks no rule, because the reader only fills in a form. Haiku reads every case correctly at about $0.16 per 1,000 tickets (1,335 tokens a ticket). The laptop was busy during this run, so the two local timings are slower than on a quiet machine (74 ms and 2.0 s in an earlier run). Per-ticket detail and every failure are in [`evals/results.md`](./evals/results.md).

Caveats, stated plainly:

- I wrote the answer key from the SOPs. In a real pilot QA and Finance would own it.
- The rules reader was written after reading the sample inbox, so 35/35 is an upper bound.
- The hosted reader was measured on the same 49 cases only, two runs each. That is a small sample.
- Replies are assembled from fixed sentences, not written by a model.

## Where things are

```
northstar/
  erp/sandbox.py            local stand-in for legacy_erp_api_spec.json (checks nothing, like the real one)
  toolbox/<tool>/           one folder per tool: tool.json (what the model reads) + tool.py (what runs)
  knowledge/policies.py     policy register (in force / retired) and search over documents in force
  semantics/
    01_glossary.ttl         SKOS: hold, write-off, excursion, reroute and what each can mean
    02_ontology.ttl         OWL: accounts, contracts, products, lots, shipments, staff, proposed actions
    graph.py                builds the knowledge graph from the exports and runs the reasoner
    04_guardrails_shacl.ttl SHACL: 19 rules, each tied to an SOP clause and an incident
    guard.py                pre_tool_use_shacl_hook
  harness/
    reader.py               the one model step (rules / Ollama / Anthropic), same form for all three
    assess.py               SOP-01 v3.2 as code
    routing.py              who picks it up: active, right region, right authority
    desk.py                 the workflow
    tracing.py              OpenTelemetry spans, saved to traces/
app.py                      Streamlit demo
evals/                      answer key, 9 added edge cases, eval script, results
tests/                      never-event tests
```

## How it maps to the four sessions

| Session | In this repo |
| :--- | :--- |
| 1 · Discovery & Scoping | `SCOPE_DOCUMENT.md`: one-page pilot spec, scored backlog with later/never, nine never-events each with a test, metrics table, four-week plan with go/stop |
| 2 · The 80/20 toolkit | One model step inside fixed steps; smallest reader that clears the bar; retrieval only over documents in force; numbers from tables, not prose; results reported as cases passed, time and cost per reader |
| 3 · Agent harness | Tool folders, look vs write tools, preview then yes, one error contract, identity bound to the signed-in agent, quarantine release kept off the tool list |
| 4 · Ontologies, guardrails, observability | Glossary → ontology → knowledge graph → SHACL guard before every tool call; OpenTelemetry trace per ticket |
