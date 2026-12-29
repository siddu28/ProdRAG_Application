"""Interactive replay of the historical chunking study."""
import altair as alt
import streamlit as st

from evaluation_data import QUALITY, SPLITS, STUDIES, ranked_rows, read_answers, read_study, selection_evidence


def score_chart(table, metric, selected):
    data = table[["label", metric]].rename(columns={metric: "score"}).copy()
    data["configuration"] = data.label.map(lambda x: x + "  *" if x == selected else x)
    base = alt.Chart(data).encode(
        y=alt.Y("configuration:N", title=None, sort=None, axis=alt.Axis(labelLimit=150, ticks=False)),
        x=alt.X("score:Q", title=None, scale=alt.Scale(domain=[0, 1], nice=False),
                axis=alt.Axis(values=[0, .25, .5, .75, 1], format=".2f")),
        tooltip=[alt.Tooltip("label:N", title="Size / target overlap"),
                 alt.Tooltip("score:Q", title=metric, format=".4f")])
    bars = base.mark_bar(height=19, cornerRadiusEnd=4).encode(
        color=alt.condition(alt.datum.label == selected, alt.value("#D5A32C"), alt.value("#319B93")))
    labels = base.mark_text(align="right", dx=-6, fontWeight="bold", color="#101B24").encode(
        text=alt.Text("score:Q", format=".3f"))
    # Place tiny scores outside their bars.
    low = base.mark_text(align="left", dx=6, color="#8195A8").encode(text=alt.Text("score:Q", format=".3f"))
    return (bars + labels.transform_filter("datum.score >= 0.23") +
            low.transform_filter("datum.score < 0.23")).properties(height=34 * len(data))


def retrieval(selected):
    st.subheader("01  /  Compare retrieval settings")
    study = st.segmented_control("Experiment", list(STUDIES), default="Chunk size",
                                 label_visibility="collapsed") or "Chunk size"
    fine = study == "Fine overlap"
    data = read_study(study)
    groups = ["Development", "Additional", "Boundary probes" if fine else "Pilot"]
    controls = st.columns([1.3, 1.15, .7, 1.65])
    split = controls[0].selectbox("Questions", groups, format_func=lambda g: f"{g} ({SPLITS[g][1]})",
                                  key="split_" + study)
    if fine:
        stage, k = "reranked", 10
        controls[1].selectbox("Ranking", ["Reranked"], disabled=True)
        controls[2].selectbox("Top K", [10], disabled=True)
    else:
        ranking = controls[1].selectbox("Ranking", ["Reranked", "Dense"])
        stage = "vector" if ranking == "Dense" else "reranked"
        depths = sorted(data.loc[data.stage == stage, "k"].unique().tolist())
        k = controls[2].selectbox("Top K", depths, index=depths.index(5), key="depth_" + stage)
    rows, n, total = ranked_rows(data, split, stage, k)
    metrics = {"evidence_coverage": f"Context coverage@{k}", "recall": f"Recall@{k}",
               "precision": f"Precision@{k}", "mrr": f"MRR@{k}", "ndcg": f"nDCG@{k}"}
    if fine:
        metrics = {"coverage": "Packed coverage", **metrics, "complete": "Packed complete"}
    else:
        metrics.update(hit=f"Hit rate@{k}", complete=f"Complete@{k}")
    metric = controls[3].selectbox("Chart metric", list(metrics), format_func=metrics.get, key="metric_" + study)
    description = ("These 12 extra stress tests target chunk boundaries and are outside the 100 golden questions."
                   if split == "Boundary probes" else
                   f"Metrics use {n} answerable questions. {total-n} unsupported cases are excluded.")
    st.caption(f"{len(rows)} settings  |  {total} questions per setting  |  {description}")
    scores = rows[["label", *metrics]].rename(columns=metrics)
    with st.container(border=True):
        chart, detail = st.columns([2.2, 1])
        with chart:
            st.markdown(f"**{metrics[metric]}**")
            st.altair_chart(score_chart(scores, metrics[metric], selected), width="stretch")
            st.caption("* Selected for deployment. Labels show chunk size / target overlap in tokens unless marked chars.")
        with detail:
            best = rows[metric].max()
            winners = rows.loc[rows[metric] == best, "label"]
            chosen = rows.loc[rows.label == selected, metric].iloc[0]
            st.metric("Highest score", f"{best:.4f}")
            st.caption("Tied settings" if len(winners) > 1 else "Leading setting")
            st.write("  /  ".join(winners))
            st.metric(f"Selected setting  |  {selected}", f"{chosen:.4f}")
            st.caption("Higher is better. Scores range from 0 to 1.")
    if fine:
        st.caption("30 dense candidates, reranked to 10. Packed results apply a 2,400-token cap after ranking. "
                   "Actual overlap can be smaller than the target because the splitter respects text boundaries.")
        scores["Mean overlap"] = rows.actual
        scores["Index chunks"] = rows.index_chunks
    else:
        st.caption("Dense search collected 15 candidates. Reranking reordered them and kept five. "
                   "K sets how many results are scored in the selected list.")
    st.dataframe(scores.rename(columns={"label": "Size / overlap"}), hide_index=True, width="stretch",
                 height="content", column_config={m: st.column_config.NumberColumn(format="%.4f")
                                                   for m in metrics.values()})
    st.download_button("Download comparison CSV", scores.to_csv(index=False),
                       file_name=f"{STUDIES[study]}-{split}-{stage}-{k}.csv", mime="text/csv",
                       icon=":material/download:", on_click="ignore")


def examples(answers):
    st.subheader("03  /  Inspect a test question")
    left, right = st.columns([1, 2.6])
    group = left.selectbox("Show", ["All questions", "Lowest faithfulness", "Incomplete evidence", "Unsupported"])
    view = answers
    if group == "Lowest faithfulness":
        view = answers[answers.answerable].sort_values("faithfulness")
    elif group == "Incomplete evidence":
        view = answers[answers.answerable & answers.complete.lt(1)]
    elif group == "Unsupported":
        view = answers[~answers.answerable]
    options = {i: f"Q{i:03}  |  {r.question}" for i,r in view.iterrows()}
    key = right.selectbox(f"Question ({len(view)})", list(options), format_func=options.get, key="case_" + group)
    row = view.loc[key]
    with st.container(border=True):
        st.caption(f"Q{key:03}  /  {row.domain}  /  {row.category}")
        st.markdown(f"**{row.question}**")
        if row.answerable:
            for col, (field, name) in zip(st.columns(4), QUALITY.items()):
                col.metric(name, f"{row[field]:.3f}")
            st.caption(f"Evidence coverage   |   Dense top 30: {row.vector_coverage:.1%}   |   "
                       f"Reranked top 10: {row.top10_coverage:.1%}   |   Packed: {row.coverage:.1%}")
        else:
            st.info("Correct abstention" if row.abstained else "Answer given despite missing evidence")
            st.caption("Unsupported questions are reviewed separately and have no RAGAS quality scores.")
        a, b = st.columns(2)
        a.markdown("**Reference**")
        a.markdown(row.reference)
        b.markdown("**Generated answer**")
        b.markdown(row.answer)
        st.caption("Review note")
        st.text(row.review)


def definitions():
    st.subheader("04  /  Metric guide")
    st.caption("K is the number of ranked chunks inspected. A chunk counts as relevant if it covers at least "
               "20% of the non-whitespace characters in any one annotated evidence span.")
    with st.container(border=True):
        a, b = st.columns(2, gap="large")
        a.markdown("""**Retrieval**

**Context coverage@K** measures the fraction of annotated text recovered, averaged over spans and questions. Overlapping characters count once.

**Complete@K** is the share of questions with all annotated evidence recovered. Packed coverage and completeness apply the same tests after the prompt token limit.

**Recall@K** measures how many of all relevant chunks were retrieved.

**Precision@K** measures how many of the returned chunks were relevant.

**Hit rate@K** is the fraction of questions with at least one relevant result.

**MRR@K** averages the reciprocal rank of the first relevant result. Rank 2 earns 0.5. A miss earns zero.

**nDCG@K** rewards all relevant results near the top, relative to an ideal ordering.""")
        b.markdown("""**Answer quality**

**Faithfulness** measures how many factual claims in the generated answer the supplied passages support.

**Answer correctness** compares the answer with the reference using 75% factual agreement and 25% semantic similarity.

**Answer relevancy** compares the original question with questions inferred from the answer. High relevancy alone cannot establish factual accuracy.

**Context recall** measures how many reference claims the judge can attribute to the supplied context. It can differ from character coverage.

**Packed ID precision and recall** count relevant chunk IDs in the prompt after clipping, using the same 20% relevance rule.

**Abstention** records whether the assistant declined to invent an answer when the documents lacked evidence.

**Latency and tokens** report mean retrieval and generation time, plus model input and output token counts per request.""")
    st.caption("Example: if the top five contain two of four relevant chunks at ranks 2 and 4, "
               "precision is 2/5, recall is 2/4 and reciprocal rank is 1/2.")


def show():
    cfg, label, quality, held, answers, sample_size, sample_n = read_answers()
    n = int(answers.answerable.sum())
    unsupported = answers[~answers.answerable]
    st.title("Evaluation")
    st.caption("Saved chunking experiments  /  11 documents  /  100 golden questions  /  70 development + 30 held-out")
    with st.container(border=True):
        a, b, c, d = st.columns(4)
        a.metric("Chunk size", f"{cfg['chunk_tokens']} tokens")
        b.metric("Target overlap", f"{cfg['overlap_tokens']} tokens")
        c.metric("Full evidence", f"{round(held.at['complete','mean'] * n)} / {n}")
        d.metric("Correct abstentions", f"{int(unsupported.abstained.sum())} / {len(unsupported)}")
        st.caption("Frozen test run  |  Dense BGE search  /  FlashRank TinyBERT  /  "
                   f"{cfg['candidate_count']} candidates  /  top {cfg['final_k']}  /  "
                   f"{cfg['context_budget_bge_tokens']:,} context tokens  /  {cfg['model']}")
    st.caption("These scores describe the original evaluation index. Live hybrid search and your uploads are outside this study.")
    retrieval(label)
    st.divider()
    st.subheader(f"02  /  RAGAS results for {label}")
    st.write("**Why this setting?** " + selection_evidence(label) +
             " It also scored higher on faithfulness, correctness and relevancy in that small comparison.")
    st.caption(f"Development sample: {sample_size} of 70 questions, {sample_n} scored. "
               f"Held-out test: {len(answers)} new questions, {n} scored. The remaining cases tested abstention. "
               "Changing the retrieval controls above does not change the frozen answer scores.")
    with st.container(border=True):
        for col, (name, vals) in zip(st.columns(4), quality.iterrows()):
            col.metric(name, f"{vals['Held-out']:.4f}")
            col.caption(f"Held-out n={n}  |  Dev {vals['Development']:.4f}")
        st.divider()
        st.markdown("**Evidence delivered to the model**")
        keys = {"precision": "Packed ID precision", "recall": "Packed ID recall", "coverage": "Packed coverage"}
        for col, (key, name) in zip(st.columns(3), keys.items()):
            col.metric(name, f"{held.at[key,'mean']:.2%}")
        st.caption(f"Measured on {n} answerable cases. ID precision is computed from labels. "
                   "LLM-judged context precision was not collected.")
        with st.expander(f"Latency and token use across all {len(answers)} requests"):
            for col, key, name in zip(st.columns(4), ["retrieval_ms","generation_ms","input_tokens","output_tokens"],
                                      ["Retrieval","Generation","Input tokens","Output tokens"]):
                col.metric(name, f"{held.at[key,'mean']:,.0f}" + (" ms" if key.endswith("_ms") else ""))
            st.caption("Means per request. Browser, authentication and chat orchestration are excluded.")
    st.download_button("Download held-out scores CSV", held.drop(columns="ids").to_csv(),
                       file_name="held-out-scores.csv", mime="text/csv", icon=":material/download:", on_click="ignore")
    examples(answers)
    definitions()


try:
    show()
except (OSError, KeyError, ValueError) as exc:
    st.error(f"The saved evaluation reports could not be loaded. Check the files in evals. {exc}")

