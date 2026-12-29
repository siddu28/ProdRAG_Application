"""Repeated warm timings of the non-neural controls. Run after the CPU model jobs."""
from time import perf_counter
from contextlib import closing

from evals.hybrid.optimize import (OUT, settings, TARGET, dataset, QdrantClient, bm25, sparse, embed_query,
                                   models, json, fuse, measure, summarize)
from evals.hybrid.baseline import distribution


def main():
    assert __debug__ and settings.LOCAL_RAG and settings.QDRANT_URL == "http://127.0.0.1:6333"
    samples, _, labels = dataset()
    sweep = json.loads((OUT/"sweep.json").read_bytes())
    best = sweep["grid"][0]["args"]
    control = json.loads((OUT/"comparison_rankings.json").read_bytes())
    model = bm25()
    results = []
    with closing(QdrantClient(url=settings.QDRANT_URL, timeout=60)) as client:
        def timed(stage, q):
            start = perf_counter()
            terms = sparse(next(model.query_embed(q)))
            if stage == "bm25":
                hits = client.query_points(collection_name=TARGET,query=terms,using="bm25",
                                           limit=30,with_payload=True).points
                order = [p.id for p in hits]
            else:
                dense = embed_query(q)
                if stage == "native":
                    hits = client.query_points(collection_name=TARGET,
                        query=models.FusionQuery(fusion=models.Fusion.RRF),
                        prefetch=[models.Prefetch(query=v, using=k, limit=30)
                                  for v,k in ((dense,"dense"),(terms,"bm25"))],
                        limit=30, with_payload=True).points
                    order = [p.id for p in hits]
                else:
                    results = client.query_batch_points(collection_name=TARGET, requests=[
                        models.QueryRequest(query=v, using=k, limit=d, with_payload=True)
                        for v,k,d in ((dense,"dense",best[0]),(terms,"bm25",best[1]))])
                    pools = {key:[p.id for p in branch.points] for key,branch in zip(("dense","bm25"),results)}
                    order = fuse(pools,*best)
            return dict(ms=round((perf_counter()-start)*1000,3), ids=order[:10])
        methods = ["native","bm25","short"]
        for name in methods:
            timed(name,"Warm up document retrieval")
        for repeat in range(2):
            for i,s in enumerate(samples):
                idx = (i+repeat)%3
                result = {name:timed(name,s["question"]) for name in methods[idx:]+methods[:idx]}
                results.append(dict(id=s["id"],repeat=repeat,**result))
            print("Finished timing pass",repeat+1,flush=True)
    summary = {}
    for name in methods:
        expected = ([r["order"][:10] for r in sweep["rows"]] if name=="short" else
                    [r["B" if name=="bm25" else "C"]["ids"][:10] for r in control])
        obs = [measure(s,r[name]["ids"],labels[s["id"]]) for r,s in zip(results,samples*2,strict=True)
               if s["answerable"]]
        summary[name] = dict(ms=distribution([r[name]["ms"] for r in results]),
                             same_set=sum(set(r[name]["ids"])==set(e) for r,e in zip(results,expected*2)),
                             scores=summarize(obs)["all"])
    print(summary)
    (OUT/"repeat.json").write_text(json.dumps(dict(summary=summary,rows=results),indent=1)+"\n")


if __name__ == "__main__":
    main()
