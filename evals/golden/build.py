"""Compile the reviewed line ranges into exact, chunk-independent evidence."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from langchain_text_splitters import RecursiveCharacterTextSplitter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CACHE = ROOT / "storage" / "golden_v1"
KEYS = dict(a="architecture", c="cronjobs", j="job_management", m="monitor_job",
            w="parallel_work_queue", h="pods_autoscale", p="paging", n="numa",
            d="database", s="svm", l="latex")
CATEGORIES = dict(F="factual", E="explanation", T="troubleshooting", C="comparison",
                  M="multi_hop", P="paraphrase", B="boundary", U="unanswerable")
TEST = {6,9,14,15,16,26,27,33,40,41,42,44,52,53,54,59,60,61,66,67,69,72,76,77,81,82,88,92,96,97}
PILOT = {2,5,10,12,19,23,28,34,38,43,46,50,55,58,64,74,80,87,91,95}
DIFFICULTY = dict(F="easy", E="medium", T="medium", C="medium", M="hard",
                  P="medium", B="hard", U="hard")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_corpus():
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    docs = manifest["files"]
    assert set(docs) == set(KEYS.values())
    assert {p.name for p in (ROOT/"DATA/true_data").iterdir() if p.is_file()} == {
        Path(d["path"]).name for d in docs.values() if "/true_data/" in d["path"]}
    texts, chunks = {}, {}
    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=120, add_start_index=True)
    for name, doc in docs.items():
        assert digest((ROOT/doc["path"]).read_bytes()) == doc["sha256"], name
        raw = (CACHE / (name + ".txt")).read_bytes()
        assert digest(raw) == doc["text_sha256"], name
        text = texts[name] = raw.decode()
        chunks[name] = []
        for part in splitter.create_documents([text]):
            start = part.metadata["start_index"]
            end = start + len(part.page_content)
            assert start >= 0 and text[start:end] == part.page_content
            chunks[name].append((start, end))
    return docs, texts, chunks


def evidence(key, ref, docs, texts):
    if ":" in ref:
        key, ref = ref.split(":")
    name = KEYS[key]
    first, _, last = ref.partition("-")
    a, b = int(first), int(last or first)
    lines = texts[name].split("\n")
    assert 1 <= a <= b <= len(lines)
    lo = sum(len(line)+1 for line in lines[:a-1])
    raw = "\n".join(lines[a-1:b])
    lo += len(raw) - len(raw.lstrip())
    excerpt = raw.strip()
    hi = lo + len(excerpt)
    assert excerpt and texts[name][lo:hi] == excerpt
    location = {}
    for unit in docs[name]["units"]:
        if lo < unit["end"] and unit["start"] < hi and unit["chars"]:
            kind = "page" if "page" in unit else "slide"
            location.setdefault(kind, []).append(unit[kind])
    assert not docs[name]["units"] or location
    return dict(document=name, lines=[a,b], start=lo, end=hi, **location), excerpt


def compile_data():
    docs, texts, chunks = read_corpus()
    samples, seen, ranges = [], set(), []
    for i, line in enumerate((HERE/"questions.psv").read_text(encoding="utf8").splitlines(), 1):
        spec, q, answer = line.split("|")
        key, refs, category = spec.split()
        assert q.strip() and answer.strip() and q.casefold() not in seen
        seen.add(q.casefold())
        split = "test" if i in TEST else "development"
        assert (category == "U") == (refs == "-")
        spans, contexts = [], []
        for ref in refs.split(",") if refs != "-" else []:
            span, text = evidence(key, ref, docs, texts)
            for other, old_split, old_id in ranges:
                if span["document"] == other["document"] and split != old_split:
                    assert span["end"] <= other["start"] or span["start"] >= other["end"], (i, old_id)
            ranges.append((span, split, i))
            spans.append(span)
            contexts.append(text)
        assert category != "M" or len(spans) >= 2
        single = any(all(s["document"] == KEYS[key] and lo <= s["start"] and hi >= s["end"]
                         for s in spans) for lo,hi in chunks[KEYS[key]]) if spans else None
        assert category != "B" or single is False, i
        samples.append(dict(id=i, domain=KEYS[key], split=split, pilot=i in PILOT,
                            category=CATEGORIES[category], difficulty=DIFFICULTY[category],
                            answerable=bool(spans), question=q, reference=answer,
                            evidence=spans, relevant_contexts=contexts,
                            baseline_single_chunk_covers_evidence=single,
                            expected_tools=["retrieve_documents"], actual_response="",
                            actual_contexts=[], actual_tools_called=[]))
    assert len(samples) == 100 and not TEST & PILOT and len(PILOT) == 20
    pilot = [s for s in samples if s["pilot"]]
    assert {s["category"] for s in pilot} == set(CATEGORIES.values())
    assert {s["domain"] for s in pilot if s["answerable"]} == set(docs)
    assert Counter(s["category"] for s in samples) == dict(zip(CATEGORIES.values(),[20,15,15,10,10,10,10,10]))
    for split, n in (("development",70),("test",30)):
        part = [s for s in samples if s["split"] == split]
        assert len(part) == n and sum(not s["answerable"] for s in part) == n//10
        assert {s["domain"] for s in part if s["answerable"]} == set(docs)
    return samples


def build(check=False):
    samples = compile_data()
    payload = dict(version=1, manifest_sha256=digest((HERE/"manifest.json").read_bytes()), rag_samples=samples)
    outputs = {"golden_dataset.json": json.dumps(payload, indent=2, ensure_ascii=False)+"\n"}
    for split in ("development", "test", "pilot"):
        selected = [s for s in samples if (s["pilot"] if split == "pilot" else s["split"] == split)]
        outputs[split+".jsonl"] = "".join(json.dumps(s,ensure_ascii=False)+"\n" for s in selected)
    for filename, content in outputs.items():
        path = HERE / filename
        if check:
            assert path.read_bytes() == content.encode(), filename
        else:
            path.write_bytes(content.encode())
    print(len(samples), "questions,", sum(len(s["evidence"]) for s in samples), "verified passages")
    print(Counter(s["category"] for s in samples))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    build(parser.parse_args().check)
