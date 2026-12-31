# Comparing two document versions

Open **Documents → My Documents**. Process [TeamGuide_v1.txt](TeamGuide_v1.txt) first and [TeamGuide_v2.txt](TeamGuide_v2.txt) second. If another sample policy is similar, index v1 separately and choose the TeamGuide document when saving v2 as a revision. Select that document, select v1 and v2, then turn on **Compare versions**. Publication is optional.

The first request compares the two guarded originals before chunk overlap. The saved result lives in PostgreSQL in `public.document_comparisons`. The key consists of previous version ID, incoming version ID and comparison algorithm. The JSONB report includes passage text, positions, counts, reasons, number of model-reviewed pairs and manual review count. It contains document content and should receive the same access protection as the originals. Deleting either version cascades to its comparisons.

## Expected demo

| Filter | What to inspect |
| --- | --- |
| Added | Donation to an emergency support fund |
| Removed | The covering colleague's confirmation of folder access |
| Modified | Annual leave increased from 25 to 30 days |
| Unchanged | 22 exact matches and a planning-calendar paraphrase accepted by Groq |

The sample produced 1 added, 1 removed, 1 modified and 23 unchanged in a live run. If Groq is unavailable or returns invalid labels, the paraphrase may appear as a possible modification with a manual review warning. That warning persists with the saved report.

## How to interpret results

* Sentence and line boundaries define passages. Very long lines are split at up to 900 characters. Identical normalized passages match by hash even when reordered. Repeated occurrences count separately.
* Local BGE aligns remaining passages using mutual nearest neighbors. An identical sentence frame with a changed number, unit, date, obligation or audience can be explained locally.
* Ambiguous matches require similarity of at least 0.74, or at least 0.60 with two shared keywords. One batch of up to eight pairs goes to Groq. Only validated labels are accepted. Unreviewed candidates are marked for manual verification. Unmatched passages become additions or removals. A major rewrite or a split sentence may therefore appear as two separate edits.
* Comparisons with more than 16 million unmatched passage combinations are declined to bound local work. Changes to layout and images are outside this text comparison.
* Owners with document read permission can compare two available versions in ascending order. An assigned reviewer also needs current access to the exact published base and a pending eligible assignment. Each report read rechecks permissions. Comparing does not publish a draft, alter retrieval or change sharing.
