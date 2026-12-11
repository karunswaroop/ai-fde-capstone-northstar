"""The tool layer. Each tool is a folder with two files:

    tool.json   what the model (and the harness) reads
    tool.py     what runs

run(s, **args) gets the signed-in session and arguments that have already been
checked against input_schema. Every failure comes back in the same shape:

    {"ok": false, "error": <words>, "next_step": <what to do>, "erp_code": <legacy code>}
"""
import importlib
import json
from dataclasses import dataclass
from pathlib import Path

from jsonschema import Draft202012Validator

from northstar.erp.sandbox import ERPError

HERE = Path(__file__).parent

ERR_HELP = {
    "E-SHP-404": "No shipment with that id. Shipment ids look like SHP-9001; check the ticket again.",
    "E-ACC-404": "No account with that id. Account ids look like ACC-011.",
    "E-LOT-404": "No lot with that id. Use lookup_inventory with a product id to list lots.",
    "E-PRD-404": "No product with that id. Product ids look like PRD-101.",
    "E-SNS-404": "No sensor log with that id. Get sensor_log_id from lookup_shipment first.",
    "E-STF-404": "No staff member with that id. Use find_approver with a role instead.",
}


class ToolError(Exception):
    def __init__(self, message, next_step, erp_code=None):
        super().__init__(message)
        self.next_step, self.erp_code = next_step, erp_code


@dataclass
class Session:
    """Who is at the desk. Writes are posted in their name, never a service account."""
    sandbox: object
    user: str
    policies: object = None


def erp(s, service, **params):
    """Call a legacy service and turn its errors into something a model can act on."""
    try:
        return getattr(s.sandbox, service)(**params)
    except ERPError as e:
        raise ToolError(str(e), ERR_HELP.get(e.code, "Check the id and try again."), e.code)


class Toolbox:
    def __init__(self):
        self.tools = {}
        for spec_file in sorted(HERE.glob("*/tool.json")):
            spec = json.loads(spec_file.read_text())
            mod = importlib.import_module(f"northstar.toolbox.{spec_file.parent.name}.tool")
            self.tools[spec["name"]] = (spec, mod.run, Draft202012Validator(spec["input_schema"]))

    def spec(self, name):
        return self.tools[name][0]

    def for_model(self, names=None):
        """Only these three keys ever go into a prompt."""
        return [{"name": s["name"], "description": s["description"], "parameters": s["input_schema"]}
                for s, _, _ in self.tools.values() if names is None or s["name"] in names]

    def call(self, s, name, args):
        if name not in self.tools:
            return {"ok": False, "error": f"No tool called {name}.", "next_step": "Use one of: " + ", ".join(self.tools)}
        spec, run, validator = self.tools[name]
        problems = sorted(validator.iter_errors(args), key=lambda e: list(e.path))
        if problems:      # refused at the door, zero ERP calls
            e = problems[0]
            where = ".".join(str(p) for p in e.path) or "arguments"
            return {"ok": False, "error": f"Bad input for {name} ({where}): {e.message}",
                    "next_step": "Fix the arguments to match the tool's input_schema and call again."}
        try:
            out = run(s, **args)
        except ToolError as e:
            return {"ok": False, "error": str(e), "next_step": e.next_step, "erp_code": e.erp_code}
        return {"ok": True, **out}
