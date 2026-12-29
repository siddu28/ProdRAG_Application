"""Phase 4 ONNX cross-encoder replay. One model per process, CPU only."""
from pathlib import Path
import json
import sys
import hashlib
from time import perf_counter, process_time

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

OUT = Path(__file__).parent / "results"


def main(model, confirm=False):
    path = Path("storage/models") / {"mini":"minilm-l6","tiny":"ms-marco-TinyBERT-L-2-v2"}[model]
    weights = next(path.glob("*.onnx"))
    tok = Tokenizer.from_file(str(path/"tokenizer.json"))
    tok.enable_truncation(max_length=512)
    tok.enable_padding()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 3
    opts.inter_op_num_threads = 1
    session = ort.InferenceSession(str(weights), opts, providers=["CPUExecutionProvider"])
    names = {i.name for i in session.get_inputs()}

    def predict(q, docs):
        pairs = tok.encode_batch([(q,t) for t in docs])
        attrs = dict(input_ids="ids",attention_mask="attention_mask",token_type_ids="type_ids")
        feed = {k:np.asarray([getattr(x,attrs[k]) for x in pairs],dtype=np.int64) for k in names}
        logits = session.run(None,feed)[0].reshape(-1)
        assert len(logits)==len(docs) and np.isfinite(logits).all()
        return logits.tolist()

    data = json.loads(Path("storage/hybrid-workload.json").read_bytes())
    predict("warm up", ["test passage"]*10)
    if confirm:
        old = json.loads((OUT/"comparison_rankings.json").read_bytes())
        sweep = json.loads((OUT/"sweep.json").read_bytes())["rows"]
        data["queries"] = [dict(id=q["id"], q=q["q"], order=p["C"]["ids"][:20])
                           for q,p,r in zip(data["queries"],old,sweep,strict=True) if r["disagree"]]
    results = []
    for turn in data["queries"]:
        ids = turn["order"]
        values, timing = [], []
        start, cpu = perf_counter(), process_time()
        for i in range(0,len(ids),10):
            values.extend(predict(turn["q"], [data["texts"][str(j)] for j in ids[i:i+10]]))
            timing.append(dict(count=len(values),ms=1000*(perf_counter()-start),
                               cpu_ms=1000*(process_time()-cpu)))
        results.append(dict(id=turn["id"], ids=ids, logits=values, timing=timing))
        if len(results)%10==0:
            print(model,len(results),flush=True)
    manifest = dict(model=model, sha256=hashlib.sha256(weights.read_bytes()).hexdigest(),
                    tokenizer=hashlib.sha256((path/"tokenizer.json").read_bytes()).hexdigest(),
                    bytes=weights.stat().st_size, runtime=ort.__version__, rows=results)
    (OUT/("confirm.json" if confirm else f"{model}.json")).write_text(json.dumps(manifest,indent=1)+"\n")


if __name__ == "__main__":
    main(sys.argv[1], "--confirm" in sys.argv)
