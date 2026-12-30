# Phase 1 · Upload comparison

## Try it in Documents

Use a test account with an empty library. Upload [Leave_v1.txt](samples/Leave_v1.txt) first and process it. It gives employees 25 days of annual leave. Upload the remaining [sample files](phase1-samples.zip) one at a time, clearing the picker between attempts.

| File | Expected behavior | Demo action |
| --- | --- | --- |
| Copy.txt | Binary duplicate | Verify that no second document appears |
| Spacing.txt | Normalized duplicate | Verify that extra spaces do not create a version |
| Reworded.txt | Possible paraphrase | Compare the wording and skip |
| RequestProcess.txt | Related or additional information | Look for the new request procedure in the file and skip |
| Handbook.txt | Possible conflicting facts | Compare 25 and 30 days side by side and skip |
| Warehouse.txt | Unrelated content | Check that a separate document appears |
| Leave_v2.txt | Same document family with a higher version number | Inspect the pending revision before publication |

Handbook.txt and Leave_v2.txt are byte-identical. Saving either first makes the other a duplicate. Use separate clean accounts to test both publication paths independently. Existing publishing permissions, approvals and effective dates still apply.

## How the comparison works

After binary and normalized duplicate checks, the application compares the incoming document with the latest eligible version of each document the uploader owns. It embeds distinct chunks and shorter passages locally with BGE. For each chunk it finds the closest chunk in the other file. It averages the two directional means to get document similarity. Coverage is the smaller of the two fractions of passages with a match scoring at least 0.82.

The application checks closely aligned passages for changes in numbers, units, weekdays and wording that indicates negation or obligation. It shows up to three suspected differences. Audience clues reduce false alarms when rules apply to different groups. Reviewers should still check the scope, dates and authority of each source. Similarity alone never proves equivalence or contradiction.

## Development results

| Expected action | Cases | Previous method | Phase 1 |
| --- | ---: | ---: | ---: |
| Skip duplicate | 2 | 2 | 2 |
| Stage revision | 1 | 1 | 1 |
| Request review | 13 | 7 | 13 |
| Create unrelated document | 2 | 2 | 2 |

The 13 reviews comprise three paraphrases, three related additions or scope differences, and seven possible conflicts. The previous method returned a generic review. Phase 1 matched all 18 expected labels on these hand-built examples, which were also used for tuning. An independent test set is needed to estimate accuracy on new uploads.

For the short 25-to-30-day edit, similarity was 0.8878 and the previous method created an independent document. For a longer example, sampling missed the change and scored 1.0000. Phase 1 flagged the changed number in both cases. Comparing more passages can increase upload time as the library grows. This step adds no Groq calls.

## Reproduce from the repository root

With the local project environment and BGE model available, run `python -m evals.versioning.comparison --baseline` and then `python -m evals.versioning.comparison`. Compare [previous predictions](comparison_baseline.json) with [Phase 1 predictions](comparison_phase1.json). This benchmark exercises document comparison separately from the upload UI and approval workflow.
