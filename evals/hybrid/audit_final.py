"""Verify the frozen prompts and review metadata for the three negative controls."""
from evals.hybrid.final_answers import cases, key, METHODS, ARCHIVE, load, OUT, json, signature, args
from app.guardrails.policy import output_issue

def main():
    rows = list(cases())
    answers = {a["key"]:a for folder in (ARCHIVE, OUT) for a in load("answers.jsonl",folder)}
    controls = []
    for method,s in rows:
        a = answers[key(s)]
        assert a["model"]==args(s)["model"] and a["id"]==s["id"]
        if s["answerable"]:
            continue
        reason = output_issue(a["answer"], s["contexts"])
        controls.append(dict(method=method,id=s["id"],key=a["key"],output_issue=reason,
                             mentions_1_5="1.5" in a["answer"],evidence_contains_1_5=any("1.5" in d for d in s["contexts"])))
        print(method,s["id"],reason,controls[-1]["mentions_1_5"],controls[-1]["evidence_contains_1_5"])
    assert len(controls)==9
    (OUT/"controls.json").write_text(json.dumps(controls,indent=2)+"\n")

if __name__ == "__main__":
    main()

