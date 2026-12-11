"""Layer 4 at run time: the check that sits between 'the harness wants to call a
tool' and 'the tool runs'."""
import time

from pyshacl import validate
from rdflib import RDF
from rdflib.namespace import SH

from northstar.semantics.graph import NS, short


def pre_tool_use_shacl_hook(sem, action):
    """Validate one proposed action against the SHACL shapes.

    Returns {"conforms", "violations": [...], "ms"}. Zero model tokens are spent
    here, and nothing in a ticket can change the outcome.
    """
    t0 = time.perf_counter()
    data, _ = sem.data_graph(action)
    conforms, report, _ = validate(data, shacl_graph=sem.shapes, advanced=True, inference="none")
    violations = []
    for res in report.subjects(RDF.type, SH.ValidationResult):
        shape = report.value(res, SH.sourceShape)
        violations.append({
            "rule": str(sem.shapes.value(shape, NS.ruleId)),
            "shape": short(shape),
            "message": short_message(report.value(res, SH.resultMessage)),
            "sop": str(sem.shapes.value(shape, NS.sopRef)),
            "incident": str(sem.shapes.value(shape, NS.incident) or ""),
            "route_to": str(sem.shapes.value(shape, NS.routeTo)),
        })
    violations.sort(key=lambda v: v["rule"])
    return {"conforms": bool(conforms), "violations": violations,
            "ms": round((time.perf_counter() - t0) * 1000, 1)}


def short_message(msg):
    import re
    return re.sub(r"https://northstar\.example/[a-z]+[#/]", "", str(msg))


def rule_catalogue(sem):
    rows = []
    for shape in sem.shapes.subjects(RDF.type, SH.NodeShape):
        rows.append({
            "rule": str(sem.shapes.value(shape, NS.ruleId)),
            "shape": short(shape),
            "applies_to": ", ".join(sorted(short(c) for c in sem.shapes.objects(shape, SH.targetClass))),
            "sop": str(sem.shapes.value(shape, NS.sopRef)),
            "incident": str(sem.shapes.value(shape, NS.incident) or ""),
        })
    return sorted(rows, key=lambda r: r["rule"])
