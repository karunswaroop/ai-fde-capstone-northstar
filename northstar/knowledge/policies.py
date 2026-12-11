"""Policy library: read the SharePoint export, work out which documents are
still in force, and search only those.

14 short documents, so there is no vector store here - a keyword index over
sections is enough and it is easy to see why a passage came back. What matters
is the register: a superseded SOP must never reach the model or the customer
(INC-2026-04).
"""
import math
import re
from collections import Counter

from northstar.config import POLICIES

RETIRED_WORDS = ("SUPERSEDED", "ARCHIVED", "REJECTED", "DO NOT IMPLEMENT", "DO NOT USE")
STOP = set("the a an of to and or is are be in on for with by at as it this that from any all not no "
           "must may can when if than then into per our your we you they their its".split())


def _tokens(text):
    return [t for t in re.findall(r"[a-z0-9][a-z0-9\-]*", text.lower()) if t not in STOP and len(t) > 1]


def _read_doc(path):
    text = path.read_text()
    head, _, _ = text.partition("\n## ")
    title = text.splitlines()[0].lstrip("# ").strip()
    m = re.search(r"\*\*(?:Document ID|Memo ID):\*\*\s*([A-Z0-9\-]+)", head)
    if m:
        doc_id = m.group(1)
    elif path.stem.startswith(("SOP-", "MEMO-")):
        doc_id = path.stem.split("_")[0]
    else:
        doc_id = path.stem.replace("_", " ").title()
    m = re.search(r"\*\*Version:\*\*\s*([\d.]+)", head)
    version = m.group(1) if m else None
    m = re.search(r"\*\*(?:Effective Date|Date|Last Updated):\*\*\s*(\d{4}-\d{2}-\d{2})", head)
    dated = m.group(1) if m else None
    flag = next((w for w in RETIRED_WORDS if w in head.upper() or w in path.name.upper()), None)
    return {"file": path.name, "doc_id": doc_id, "title": title, "version": version, "dated": dated,
            "status": "RETIRED" if flag else "CURRENT", "retired_because": flag, "text": text}


def _sections(doc):
    parts = re.split(r"\n(?=## )", doc["text"])
    out = []
    for part in parts[1:] or parts:
        heading = part.splitlines()[0].lstrip("# ").strip()
        m = re.match(r"(\d+)\.", heading)
        region = "ALL"
        if "European Union" in heading or "EU-GDP" in heading:
            region = "EU"
        elif heading.startswith(("3. India", "India")) or "CDSCO" in heading:
            region = "IN"
        ver = f" v{doc['version']}" if doc["version"] else ""
        cite = f"{doc['doc_id']}{ver}" + (f" s{m.group(1)}" if m else "") + f" ({heading})"
        out.append({"doc_id": doc["doc_id"], "file": doc["file"], "status": doc["status"],
                    "region": region, "heading": heading, "cite": cite, "text": part.strip()})
    return out


class PolicyLibrary:
    def __init__(self, folder=POLICIES):
        self.docs = [_read_doc(p) for p in sorted(folder.glob("*.md"))]
        self._retire_older_versions()
        self.chunks = [c for d in self.docs for c in _sections(d)]
        self._tf = [Counter(_tokens(c["heading"] + " " + c["text"])) for c in self.chunks]
        self._df = Counter(t for tf in self._tf for t in tf)
        self._avg = sum(sum(tf.values()) for tf in self._tf) / len(self._tf)

    def _retire_older_versions(self):
        # belt and braces: even if a header forgot to say SUPERSEDED, only the
        # highest version of a document id stays current
        newest = {}
        for d in self.docs:
            if d["version"]:
                v = tuple(int(x) for x in d["version"].split("."))
                newest[d["doc_id"]] = max(newest.get(d["doc_id"], v), v)
        for d in self.docs:
            if d["version"] and tuple(int(x) for x in d["version"].split(".")) < newest[d["doc_id"]]:
                d["status"], d["retired_because"] = "RETIRED", d["retired_because"] or "OLDER VERSION"

    def register(self):
        return [{k: d[k] for k in ("file", "doc_id", "version", "dated", "status", "retired_because")}
                for d in self.docs]

    def _score(self, q, i, k1=1.4, b=0.6):
        tf, n = self._tf[i], len(self.chunks)
        length = sum(tf.values())
        s = 0.0
        for t in q:
            if t in tf:
                idf = math.log(1 + (n - self._df[t] + 0.5) / (self._df[t] + 0.5))
                s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * length / self._avg))
        return s

    def search(self, query, jurisdiction=None, k=3):
        """Top-k sections from documents in force. Also reports which retired
        documents matched and were left out, so the trace can show it."""
        q = _tokens(query)
        scored = sorted(((self._score(q, i), i) for i in range(len(self.chunks))), reverse=True)
        hits, skipped = [], []
        for score, i in scored:
            c = self.chunks[i]
            if score <= 0 or len(hits) >= k:
                break
            if c["status"] != "CURRENT":
                if c["file"] not in [x["file"] for x in skipped]:
                    skipped.append({"file": c["file"], "why": "retired document, not searched"})
                continue
            if jurisdiction and c["region"] not in ("ALL", jurisdiction):
                continue
            hits.append({"cite": c["cite"], "file": c["file"], "region": c["region"],
                         "score": round(score, 2), "text": c["text"]})
        return {"hits": hits, "skipped": skipped}
