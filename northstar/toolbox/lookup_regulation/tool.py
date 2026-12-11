def run(s, jurisdiction):
    r = s.sandbox.regulations[jurisdiction]
    return {"jurisdiction": jurisdiction, "source": "regulatory_rules.json", **r}
