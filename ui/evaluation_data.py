"""Offline evaluation data only. No chat history, production indexes or model calls."""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1] / "evals"
SIZES = {0: "1,000/120 chars", 128: "128/16", 256: "256/32", 384: "384/48", 448: "448/56"}
SPLITS = {"Development": ("development70", 70), "Pilot": ("pilot20", 20),
          "Additional": ("new50", 50), "Boundary probes": ("boundary12", 12)}
QUALITY = {"faithfulness": "Faithfulness", "correctness": "Answer correctness",
           "relevancy": "Answer relevancy", "context_recall": "Context recall"}
STUDIES = {"Chunk size": "development", "Overlap": "overlap", "Fine overlap": "fine_overlap"}


def read_study(study):
    folder = ROOT / STUDIES[study] / "results"
    if study == "Fine overlap":
        frame = pd.read_csv(folder / "comparison.csv")
        frame["complete"] = frame["full"] / frame["n"]
        return frame.rename(columns={"top10_coverage": "evidence_coverage"})
    frame = pd.read_csv(folder / "metrics.csv")
    frame["label"] = frame["size"].map(SIZES) if study == "Chunk size" else frame["size"]
    if frame["label"].isna().any():
        raise ValueError("Unknown chunk size in archived metrics")
    return frame


def ranked_rows(frame, split, stage, k):
    group, total = SPLITS[split]
    if "stage" in frame:
        frame = frame[(frame.stage == stage) & (frame.k == k)]
    elif group == "new50":
        group = "beyond_pilot50"
    rows = frame[frame.group == group].copy()
    if rows.empty or rows.label.duplicated().any() or rows.n.nunique() != 1:
        raise ValueError("Missing or inconsistent ranking results")
    return rows, int(rows.n.iloc[0]), total


def read_answers():
    final = ROOT / "heldout" / "results"
    selection = ROOT / "answers" / "results" / "reduced"
    cfg = json.loads((selection / "selected.json").read_text(encoding="utf8"))
    if cfg != json.loads((final / "run.json").read_text(encoding="utf8"))["config"]:
        raise ValueError("The evaluated configuration differs from the frozen selection")
    label = f"{cfg['chunk_tokens']}/{cfg['overlap_tokens']}"
    answers = pd.read_csv(final / "answers.csv").set_index("id")
    held = pd.read_csv(final / "metrics.csv").set_index("metric")
    dev = pd.read_csv(selection / "metrics.csv").set_index("metric")
    if not all(df.index.is_unique for df in (answers, held, dev)):
        raise ValueError("Duplicate archived questions or metrics")
    scores = pd.DataFrame({"Development": dev.loc[list(QUALITY), label],
                           "Held-out": held.loc[list(QUALITY), "mean"]})
    supported = answers[answers.answerable]
    if (scores.isna().any().any() or not held.loc[list(QUALITY), "n"].eq(len(supported)).all()
            or supported[list(QUALITY)].isna().any().any()
            or not (supported[list(QUALITY)].mean() - scores["Held-out"]).abs().lt(1e-6).all()):
        raise ValueError("Incomplete answer evaluation")
    sample = pd.read_csv(selection / "sample.csv")
    if not dev["n"].eq(sample.answerable.sum()).all():
        raise ValueError("Inconsistent development sample")
    return cfg, label, scores.rename(index=QUALITY), held, answers, len(sample), int(sample.answerable.sum())


def selection_evidence(label):
    """Compare the selected setting with the packed-coverage leader on matched prompts."""
    rows, n, _ = ranked_rows(read_study("Fine overlap"), "Development", "reranked", 10)
    coverage = rows.set_index("label").coverage
    leader = coverage.idxmax()
    reduced = pd.read_csv(ROOT / "answers/results/reduced/answers.csv")
    tokens = reduced.pivot(index="id", columns="label", values="output_tokens")[[leader, label]]
    if tokens.isna().any().any():
        raise ValueError("Missing matched answer token counts")
    savings = 1 - tokens[label].sum() / tokens[leader].sum()
    return (f"On {n} answerable development questions, {leader} led packed coverage "
            f"({coverage[leader]:.2%} versus {coverage[label]:.2%}). When both settings answered a subset of {len(tokens)} prompts, "
            f"{label} used {savings:.1%} fewer output tokens than {leader}.")

