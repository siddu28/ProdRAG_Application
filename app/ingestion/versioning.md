# Document lifecycle · Phase 1

## Local audit on 29 December 2026

| Source | Files | Chunks | Visibility |
|---|---:|---:|---|
| true | 6 | 125 | Shared |
| noisy | 2 | 151 | Shared |
| uploads | 1 | 12 | Private to its owner |
| Total | 9 | 288 | |

All eight shared originals matched SHA-256 hashes in the 11-file evaluation manifest. The evaluation corpus has three additional files. The private upload belongs only to the local library. Both shared source groups have equal standing. Folder labels carry no information about authority or freshness.

Each original had a processed JSON file in the bge256_v1 profile. The audit found zero exact duplicate groups within a visibility scope. The private upload matched the PostgreSQL owner, filename, chunk count and digest prefix. Both enterprise_rag_local_bge256_v1 and enterprise_rag_local_bge256_hybrid_v1 matched the expected 288 point IDs, source names, folders, workspaces and chunk texts. This checks payloads only. It does not recompute vectors, reparse originals or verify the factual currency of content.

## Existing behavior and gaps

- uploads.py uses 16 hex characters of the file digest in its path. A changed file with the same name gets HTTP 409. Repeating an identical upload can still run ingestion again.
- processor.py writes the original, processed JSON and path/index-based UUIDs. Replacing a shared file in place can overwrite its original and leave surplus points when the new file has fewer chunks. Preserve immutable originals and use version-specific point IDs before enabling replacements.
- database.uploaded updates a single documents row per user and filename. Its revision UUID contributes to cache partitioning. It has no shared library records. An upload time or local file timestamp cannot establish policy validity.
- The Qdrant workspace filter includes shared and authorized private points. Both branches will need the same validity restrictions in Phase 4. Keep workspace filtering in place.
- answer_cache.partition includes the user, thread, revision, model, collection and settings. Private uploads trigger invalidation. Shared policy changes and time-based expiry will need their own invalidation strategy in Phase 5.

## Catalog contract

The PostgreSQL 16 migration adds two tables alongside the existing documents table. Phase 1 created a snapshot. Phase 2 updates the catalog for private uploads.

| Field | Meaning |
|---|---|
| document_catalog.document_id | Stable logical UUID. Owner, source group and filename identify an initial import. Future renames require identity resolution. |
| owner_id | NULL only for shared true/noisy documents. Private rows reference users and cascade on account deletion. Queries must scope by owner before matching or displaying data. |
| document_versions.version_id | UUID for one imported or proposed revision. The owner is inherited through document_id. |
| version_number, supersedes | Positive local sequence and optional predecessor from the same document. Baseline 1 means first observation, independent of publisher revision. |
| content_hash, raw_key | Full SHA-256 of original bytes and relative storage/raw path. The hash identifies identical bytes only. Legacy paths can still change. |
| profile, chunks | Chunking profile and count at import. |
| recorded_at, uploaded_at | Database observation time and separate original upload time when known. |
| effective_from, effective_until | Time zone aware validity window with inclusive start and exclusive end. Unknown boundaries require a policy decision. |
| source_authority, last_verified_at | Source provenance and most recent content verification, both unknown on import. |
| status | Pending entries await review. At most one active version per logical document. Superseded versions have replacements, expired ones passed their validity window, archived ones were withdrawn, and failed ones could not be published. |

All nine initial versions are pending. No date, approval or authority was inferred. They remain searchable under existing rules. Future activation must verify indexing, approval and validity before switching versions. Only the allowed statuses, unique active version, date ordering and same-document predecessor constraints are enforced now. Transition scheduling and cycle prevention belong in the later publication workflow.

## Inspect the snapshot

Run in enterprise_rag as the local administrator. This aggregate omits private filenames.

```sql
SELECT source_group, status, count(*) AS versions, sum(chunks) AS chunks
FROM document_catalog JOIN document_versions USING (document_id)
GROUP BY source_group, status ORDER BY source_group;
```

## Repeat the audit

From the repository root with local PostgreSQL and Qdrant running, use a quiet ingestion window. The default command is read-only and compares originals, processed JSON, legacy upload rows and configured Qdrant collections. It checks both collections when hybrid is selected.

```powershell
$env:LOCAL_RAG = 'true'
.\.venv-local\Scripts\python.exe -m app.ingestion.catalog_audit
```

Append `--seed` to apply document_catalog.sql and import missing baseline records in one PostgreSQL transaction. The first run added nine records and a repeat added zero. A changed existing record stops the transaction. Missing sources are never deleted from the catalog. The snapshot cannot recover previously overwritten versions or track future changes automatically. There is no distributed lock across filesystem, Qdrant and PostgreSQL.

The legacy profile keeps its original upload behavior. Keep the catalog and staged files together when backing up the BGE profile.

Run the tests including the isolated rollback-only PostgreSQL schema with

```powershell
$env:TEST_CATALOG_DB = '1'
.\.venv-local\Scripts\python.exe -m unittest discover -s tests -p test_catalog_audit.py -v
```

## Phase 2 · Private upload classification

The local BGE upload endpoint now takes an account-scoped PostgreSQL transaction lock and compares only the authenticated owner's uploads. Shared sample ingestion and legacy-profile uploads remain unchanged. On an existing installation run the baseline seed before enabling this flow. API startup applies the additive schema including the staged flag.

| Signal | Outcome |
|---|---|
| Full SHA-256 matches an existing nonfailed version | Return the existing version even under another filename. Skip parsing, embeddings, indexing and cache invalidation. |
| Same normalized content hash within the same account and format | After extraction and privacy checks, skip splitting, embeddings, indexing and cache invalidation. |
| Single clear match by identical filename, explicit document or policy ID, or a higher numeric version suffix with the same normalized stem | Add a pending revision linked to the prior record. |
| Multiple candidates, conflicting IDs on a matching name, older suffix, similar filename, matching title or high semantic similarity | Ask the user to choose a revision target or a separate upload. A separate document needs its own filename. |
| No match | Index normally, register a baseline and invalidate the owner's answer cache. |

The local sequence records arrival order. A publisher's v10 following v2 can be the second observed version. No publication or effective date is inferred. The supersedes field on a staged row identifies its proposed predecessor only.

The classifier compares the latest nonfailed version per document. It samples up to 450 characters each from the first, middle and last guarded chunks and uses normalized BGE passage vectors. Cosine of at least 0.90 triggers review. This is an initial heuristic. Similar templates can produce false positives and small changes outside the samples can be missed. The classifier embeds the comparison samples again on each distinct upload, so cost grows with the private library. There are no additional generative calls.

POST /documents returns an action of new, duplicate or revision. Ambiguity returns HTTP 409 with candidate version IDs. The UI resubmits the file with choice set to the selected version ID or separate. The server rechecks ownership and candidates. Unconfirmed files remain temporary.

The original revision and its masked chunk JSON live under storage/staged/raw and storage/staged/processed/bge256_v1 respectively, addressed by raw_key. Staged rows have staged=true. They never write Qdrant points, change the indexed document count or invalidate cached answers. The audit checks the indexed corpus only. Protect staged originals like existing raw uploads because they can contain personal information. Filesystem writes, Qdrant and PostgreSQL do not share a transaction. A failed write can require orphan cleanup.

Inspect a single account by binding its UUID to the owner parameter in your SQL client.

```sql
SELECT c.filename, v.version_number, v.status, v.staged, v.uploaded_at,
       v.version_id, v.supersedes
FROM document_catalog c JOIN document_versions v USING(document_id)
WHERE c.owner_id = :owner
ORDER BY c.filename, v.version_number;
```

**Try it** with a new HR_v1.txt, a byte-for-byte renamed copy, then HR_v2.txt with a changed sentence. Expect one indexed document, one skipped duplicate and a staged second version. Upload the revised text with another small edit under an unrelated name to test the review prompt. A precise way to trigger review is to use the same explicit Title line in both files with distinct filenames and different bodies.

## Phase 2.1 · Normalized content hashing

Each version has two separate fingerprints in PostgreSQL. The existing content_hash covers all original bytes. The new normalized_content_hash covers the complete canonical text, including a policy version, format and normalization mode in its SHA-256 input. Both are per document version. The three-chunk BGE sample is used only after both checks miss.

For private BGE uploads the server first checks file bytes within the authenticated account. On a miss, it extracts text and runs the existing privacy and safety checks. It fingerprints original text before masking can make distinct values look identical. Only guarded text reaches the splitter and embedding model. No canonical text is persisted by this check. A duplicate response identifies the match as binary or normalized, including when the matching version is staged.

For ordinary prose in TXT, PDF, DOCX and PPTX, Unicode NFC and whitespace folding make repeated blanks and line wrapping equivalent. Case, punctuation and numbers remain significant. The conservative structure detector keeps literal text for suspected code, indentation and tables. Markdown, CSV and HTML retain source whitespace. Text files use strict UTF-8 with optional BOM and normalized line endings. Invalid UTF-8 skips the text hash. Comparisons stay within a file extension.

This is a text-only heuristic. Extraction may miss images, annotations, fonts and layout changes. Formatting-sensitive content can trigger review or a pending revision even for small edits. Preserve originals separately if visual differences matter.

### Backfill

Run after seeding an older catalog. This command verifies the binary hash of every missing nonfailed version against its raw file, including staged originals, and fills only missing normalized hashes in one transaction. No Qdrant or cache writes occur. If the originals have drifted, resolve the mismatch before retrying.

```powershell
$env:LOCAL_RAG = 'true'
.\.venv-local\Scripts\python.exe -m app.ingestion.content_hash
```

To check coverage without exposing individual hashes, run

```sql
SELECT count(*) AS versions, count(normalized_content_hash) AS fingerprinted
FROM document_versions WHERE status <> 'failed';
```

Try uploading a sentence in a TXT file, then a renamed copy with an extra space between words. Expect a normalized duplicate. Change 15 to 25 under the original name and expect a pending revision.

## Phase 3 · Publication and restore

In Streamlit, **Documents → All Documents** lists the active shared and private sources available to your account. **Shared Knowledge Base** shows only published shared sources and is read-only. **My Documents** contains uploads and version controls. The counts follow the selected view. Active chunks exclude historical and pending revisions and count each chunk once across the two indexes.

Open **My Documents → Manage document versions** and select a document. Each entry shows the source filename, local sequence, chunk count and state. Publish a pending revision or restore a superseded version. These controls apply to your private uploads. Shared documents remain administrator-managed.

1. New uploads are indexed and verified immediately. Changed files are staged. Search continues to use the published copy until the owner selects **Publish**.
2. The server serializes the operation with uploads for that owner and checks the active version ID against the one shown by the UI. A stale selection requires a refresh.
3. Before publishing, the server verifies the raw file hash, extracts and screens the source again and compares the resulting chunks with the staged JSON. A mismatch stops publication.
4. Revision paths include the version UUID. Each chunk gets a deterministic point ID from its path and index. Both local hybrid and dense collections retain earlier points for rollback. Payloads contain document_id, version_id, version_number and zero-based chunk_index. Mutable publication status lives in PostgreSQL.
5. The server reads back the submitted points and verifies IDs, expected payload fields, dense dimensions and the presence of the hybrid sparse vector. Only then does one database transaction supersede the previous version, activate the target, update the upload count and rotate the account revision. A restore rechecks the retained points before switching. published_at records the most recent activation.
6. Each question uses a snapshot of active version IDs from PostgreSQL scoped to shared documents and the authenticated owner. The workspace and version filters apply before dense and BM25 candidate selection. The cache scope includes the version snapshot. After a successful switch, old account cache entries are invalidated.

**Failure handling.** A failed write or read-back leaves the previous version active. Partially written points may remain in Qdrant. The active ID filter excludes them and retrying the same pending revision reuses the point IDs. The audit can flag unexpected points until retry succeeds. The filesystem and Qdrant do not participate in PostgreSQL transactions.

**Storage.** The original baseline remains in storage/raw and storage/processed. Revision files stay in storage/staged/raw and storage/staged/processed even after publication. Never clear these directories as temporary data. The staged flag indicates a pending publication, independently of where a file lives.

**Baseline setup.** On an existing local BGE installation, use the hybrid profile with both collections ready. After seeding the catalog and backfilling normalized hashes, run the following from the repository root before serving queries.

```powershell
$env:LOCAL_RAG = 'true'
.\.venv-local\Scripts\python.exe -m app.ingestion.publication
.\.venv-local\Scripts\python.exe -m app.ingestion.catalog_audit
```

The migration labels existing baseline points in place, checks them and marks the previously searchable baselines active. Rerunning skips already published rows. New shared sources added through CLI ingestion also require the seed, hash and publication steps. Re-ingesting a published shared file cannot replace its contents through the regular CLI.

**Scope.** Active means selected for current search. It does not certify factual freshness or set effective dates. Historical date queries, conflict resolution and revalidation of claims in chat memory are later phases. An in-flight question can finish using the snapshot it started with.
