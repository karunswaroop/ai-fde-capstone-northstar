def run(s, query, jurisdiction=None):
    return s.policies.search(query, jurisdiction)
