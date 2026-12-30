"""Local development pairs. Labels describe the intended upload hint, not verified policy truth."""
from pathlib import Path
from hashlib import sha256
import json
import sys
import numpy as np

from app.ingestion.content_hash import normalized_hash
from app.ingestion.versioning import evidence, sample
from app.services.retrieval.embedding import embed_texts
from app.services.retrieval.token_budget import split_document

BASE = "Employees are entitled to 25 days of annual leave."
RULE = "Employees may work remotely on Fridays."
MORE = "Requests for annual leave must be submitted through the employee portal."
OTHER = "The inventory scanner synchronizes warehouse stock every ten minutes."
LONG = ("Warehouse clerks scan the inventory barcode before loading each delivery truck. " * 35
        + "\n\n" + BASE + "\n\n" + "Dispatch supervisors check the manifest before releasing a shipment. " * 200)
PAIRS = [
    ("copy", BASE, BASE, "duplicate"),
    ("spacing", BASE, BASE.replace("25 days", "25    days"), "duplicate"),
    ("paraphrase", BASE, "Every employee receives 25 paid vacation days per year.", "semantic_duplicate"),
    ("reworded", "All staff must complete safety training every year.",
     "Annual safety training is mandatory for all employees.", "semantic_duplicate"),
    ("reordered", BASE+"\n\n"+MORE, MORE+"\n\n"+BASE, "semantic_duplicate"),
    ("number", BASE, BASE.replace("25", "30"), "potential_conflict"),
    ("negation", RULE, RULE.replace("may", "may not"), "potential_conflict"),
    ("opposites", "Remote work is permitted for employees.", "Remote work is prohibited for employees.", "potential_conflict"),
    ("unit", "The startup timeout is 30 seconds.", "The startup timeout is 30 minutes.", "potential_conflict"),
    ("weekday", "Orientation takes place every Monday.", "Orientation takes place every Tuesday.", "potential_conflict"),
    ("scope", BASE, BASE.replace("Employees", "Contractors").replace("25","15"), "complementary"),
    ("extra", BASE, BASE+"\n\n"+MORE, "complementary"),
    ("related", BASE, MORE, "complementary"),
    ("unrelated", BASE, OTHER, "new"),
    ("unrelated2", RULE, "Kubernetes restarts unhealthy pods after a failed liveness probe.", "new"),
    ("revision", BASE, BASE.replace("25", "30"), "revision"),
    ("long_change", LONG, LONG.replace("25 days", "30 days"), "potential_conflict"),
    ("buried", LONG, BASE.replace("25","30"), "potential_conflict"),
]


def run(baseline):
    from tempfile import TemporaryDirectory
    results = []
    with TemporaryDirectory() as temp:
        for case, old, new, expected in PAIRS:
            first, second = ("Rules_v1.txt","Rules_v2.txt") if case=="revision" else ("Policy.txt","Notes.txt")
            paths = [Path(temp)/first, Path(temp)/second]
            for p, content in zip(paths, (old,new)):
                p.write_text(content,encoding="utf8")
            result = dict(case=case, expected=expected)
            if (sha256(paths[0].read_bytes()).digest()==sha256(paths[1].read_bytes()).digest()
                or normalized_hash(paths[0],old)==normalized_hash(paths[1],new)):
                result["prediction"]="duplicate"
            else:
                a,b=split_document(old),split_document(new)
                if baseline:
                    x,y=sample(a),sample(b)
                    vectors=np.asarray(embed_texts([x,y]))
                    score=float(vectors[0] @ vectors[1] / np.prod(np.linalg.norm(vectors,axis=1)))
                    reason,auto=evidence(second,y,first,x,score)
                    result.update(prediction="revision" if auto else "review" if reason else "new",
                                  similarity=round(score,4))
                else:
                    from app.ingestion.versioning import compare_pair
                    from app.ingestion.comparison import profile
                    match = compare_pair(second, profile(b,embed_texts), first, profile(a,embed_texts))
                    result.update(prediction=match["classification"] if match else "new",
                                  similarity=match["similarity"] if match else None)
            results.append(result)
            print(case,result["prediction"],result.get("similarity"), flush=True)
    out = "comparison_baseline.json" if baseline else "comparison_phase1.json"
    Path(__file__).with_name(out).write_text(json.dumps(results,indent=2)+"\n",encoding="utf8")


if __name__ == "__main__":
    run("--baseline" in sys.argv)
