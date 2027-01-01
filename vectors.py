"""How small can the vectors get before the search gets worse? Uses FAISS on this PC, not Azure AI Search.

  python vectors.py load    download more FCA chapters and create their vectors (once)
  python vectors.py test    compare shorter and compressed vectors
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from evaluate import QUESTION_FILES
from measure import patiently
from notes import embed

HERE = Path(__file__).parent
SAVED = HERE / "data/more_rules.npz"
# Conduct, treating customers, credit, insurance, mortgages, client money and supervision.
CHAPTERS = ("disp2 disp3 disp4 prin2 prin2a cobs2 cobs4 cobs6 cobs9 cobs11 icobs4 icobs8 conc3 conc5 conc7 mcob4 "
            "mcob13 sysc3 sysc4 sysc10 sup15 cass5 cass7 bcobs5").split()
LONGEST = 16_000  # letters, to stay inside the embedding model's limit


def load():
    from get_rules import LETTERS, clean, download
    with ThreadPoolExecutor(4) as pool:
        provisions = [p for chapter in pool.map(download, CHAPTERS) for p in chapter]
    rules = {}
    for p in provisions:
        text = clean(p["Content"])
        if text:
            name = p["ProvisionName"] + LETTERS.get(p["ProvisionType"], "")
            rules[name] = f"{name} ({p['ProvisionType']})\n{p['SectionName']} - {p['SubSectionName']}\n{text}"[:LONGEST]
    names, texts = list(rules), list(rules.values())
    groups = [texts[start:start + 32] for start in range(0, len(texts), 32)]
    with ThreadPoolExecutor(3) as pool:
        vectors = [v for group in pool.map(lambda g: patiently(embed, g), groups) for v in group]
    main = json.loads((HERE / "data/chunks.json").read_text(encoding="utf-8"))
    names += [chunk["rule"] for chunk in main]
    vectors += [chunk["vector"] for chunk in main]
    np.savez(SAVED, names=names, vectors=np.array(vectors, dtype="float32"))
    print(len(names), "rules saved")


def shorten(vectors, size):
    """This embedding model puts the most important numbers first, so the rest can be cut off."""
    short = vectors[:, :size]
    return np.ascontiguousarray(short / np.linalg.norm(short, axis=1, keepdims=True), dtype="float32")


def build(size, kind):
    """kind is float (4 bytes a number), int8 (1 byte) or bit (1 bit)."""
    import faiss
    if kind == "float":
        return faiss.IndexFlatIP(size)
    if kind == "int8":
        return faiss.IndexScalarQuantizer(size, faiss.ScalarQuantizer.QT_8bit, faiss.METRIC_INNER_PRODUCT)
    return faiss.IndexBinaryFlat(size)


def bits(vectors):
    return np.packbits(vectors > 0, axis=1)


def test():
    saved = np.load(SAVED)
    names, vectors = list(saved["names"]), saved["vectors"]
    questions = [q for name in QUESTION_FILES
                 for q in json.loads((HERE / f"tests/{name}.json").read_text(encoding="utf-8")) if q["rules"]]
    asked = np.array(embed([q["question"] for q in questions]), dtype="float32")
    table, best = [], None
    for size in (1536, 768, 512, 256):
        for kind in ("float", "int8", "bit", "bit, then float for the best 50"):
            base, x, q = kind.split(",")[0], shorten(vectors, size), shorten(asked, size)
            index, (xs, qs) = build(size, base), (bits(x), bits(q)) if base == "bit" else (x, q)
            if not index.is_trained:
                index.train(xs)
            index.add(xs)
            start = time.perf_counter()
            for _ in range(20):
                found = index.search(qs, 50 if "then" in kind else 10)[1]
                if "then" in kind:  # the full vectors can stay on disk, as only 50 are read
                    found = np.array([row[np.argsort(-(x[row] @ one))[:10]] for row, one in zip(found, q)])
            taken = (time.perf_counter() - start) / 20 / len(q)
            best = found if best is None else best
            ranks = [next((place for place, i in enumerate(row, 1) if names[i] in question["rules"]), 99)
                     for row, question in zip(found, questions)]
            table.append({"numbers": size, "kind": kind, "kb_in_memory": round(index.ntotal * index.code_size / 1024),
                          "right_rule_top_5": f"{sum(r <= 5 for r in ranks)}/{len(ranks)}",
                          "right_rule_top_10": f"{sum(r <= 10 for r in ranks)}/{len(ranks)}",
                          "same_top_10_as_full": round(float(np.mean([len(set(a) & set(b)) / 10
                                                                      for a, b in zip(found, best)])), 2),
                          "ms_per_search": round(taken * 1000, 3)})
            print(table[-1])
    (HERE / "results/vectors.json").write_text(json.dumps({"rules": len(names), "tests": table}, indent=2),
                                               encoding="utf-8")


if __name__ == "__main__":
    load() if sys.argv[1:] == ["load"] else test()
