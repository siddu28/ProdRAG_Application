"""Token-aware recursive splitting with verified source offsets."""
from functools import lru_cache
import json
from pathlib import Path
from statistics import mean

from langchain_text_splitters import RecursiveCharacterTextSplitter
from tokenizers import Tokenizer
from evals.baseline.run import HERE, ROOT, PILOT, OUT as BASE, digest, passages, read_corpus

SIZES = (128,256,384,448)
OUT = Path(__file__).resolve().parent / "results"


def load():
    meta = json.loads((BASE/"run.json").read_bytes())["meta"]
    assert digest((HERE/"manifest.json").read_bytes()) == meta["manifest_sha256"]
    assert digest(PILOT.read_bytes()) == meta["pilot_sha256"]
    samples = [json.loads(line) for line in PILOT.read_bytes().splitlines()]
    assert len(samples)==20 and all(s["pilot"] and s["split"]=="development" for s in samples)
    path = ROOT/"storage/models/bge/tokenizer.json"
    assert digest(path.read_bytes())==json.loads((HERE/"manifest.json").read_bytes())["tokenizer_sha256"]
    tok = Tokenizer.from_file(str(path))
    tok.no_truncation()
    tok.no_padding()
    return tok, samples, read_corpus()


def split(text, splitter):
    # LangChain's default start-index estimate subtracts token overlap from a character offset.
    # Locate text monotonically and require coverage of every non-whitespace character.
    ranges = []
    end = 0
    for chunk in splitter.split_text(text):
        start = text.find(chunk, max(0,end-len(chunk)+1, ranges[-1][0]+1 if ranges else 0))
        if start < 0 or text[end:start].strip():
            raise ValueError(f"Unaligned chunk at {end}: {chunk[:45]!r}")
        end = start+len(chunk)
        ranges.append((start,end))
    assert not text[end:].strip()
    return ranges


def make(size,tok,data,overlap_tokens=None):
    docs,texts,original = data
    @lru_cache(maxsize=32000)
    def length(x):
        return len(tok.encode(x,add_special_tokens=False).ids)
    if size:
        target = size//8 if overlap_tokens is None else overlap_tokens
        splitter = RecursiveCharacterTextSplitter(chunk_size=size,chunk_overlap=target,length_function=length)
        ranges = {key:split(text,splitter) for key,text in texts.items()}
    else:
        ranges = original
    corpus = passages(docs,texts,ranges)
    lengths = [length(p["text"]) for p in corpus.values()]
    overlap = [length(texts[key][b:a]) if b<a else 0 for key,rs in ranges.items()
               for (_,a),(b,_) in zip(rs,rs[1:])]
    stats = dict(chunks=len(corpus),max_tokens=max(lengths),mean_tokens=round(mean(lengths),2),
                 mean_overlap=round(mean(overlap),2),over_512=sum(n+2>512 for n in lengths),
                 duplicates=len(corpus)-len({(p["source"],p["text"]) for p in corpus.values()}))
    return corpus,stats


if __name__=="__main__":
    tokenizer,_,data=load()
    for size in (0,*SIZES):
        print(size,make(size,tokenizer,data)[1])
