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

The PostgreSQL 16 migration adds two tables alongside the existing documents table. The app continues to use its existing queries. No runtime code reads the catalog or updates it automatically yet.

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

The legacy path stays available by leaving these tables unused. No collection or cache rollback is needed. Avoid deleting the catalog once future versions reference it.

Run the tests including the isolated rollback-only PostgreSQL schema with

```powershell
$env:TEST_CATALOG_DB = '1'
.\.venv-local\Scripts\python.exe -m unittest discover -s tests -p test_catalog_audit.py -v
```

**Phase 2** will classify incoming files within the authorized scope using full hashes, explicit identifiers and candidate matches. Similarity alone must never retire an existing source.
