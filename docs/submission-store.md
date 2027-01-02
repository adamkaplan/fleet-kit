# Submission store format

`SubmissionStore` is implemented in `fleetkit/exec_client/client.py` and is a
thin filesystem shell around the compiled Lean admission machine. The
authoritative policy decision still comes from `exec.admission_step`; Python only
maps an exact domain key to a file, validates its bound and binding, and commits
the resulting bytes. It remains importable from both `fleetkit.exec_client` and
`fleetkit.exec_client.client`.

## Current generation

The canonical path is a small `submission-store.v3` manifest. Both prior v2
shapes are migrated explicitly, under the same store lock: the original
`{schema,generation,entries_dir,legacy_files}` manifest and the bound
`{schema,store_id,generation,base_path,entries_dir,legacy_files}` manifest.
Preparation uses a different generation-scoped entries directory; the old
manifest and entries remain unchanged until the one canonical manifest replace.
Unknown schemas are refused rather than relabelled. The v3 manifest binds one
opaque store ID, generation, and exact absolute physical base path to every entry.
The one recognized platform alias is `/var` to `/private/var`; arbitrary symlink
aliases and a different manifest path are refused. Each
domain key is hashed with SHA-256 into a sharded `*-entries/` directory and a
separate exact membership index. The envelope, index, hash path, shard, store ID,
generation, and base namespace must agree. An indexed but absent entry is a
`missing_submission_entry` integrity failure, never first use. A missing index
is not admitted as a complete v3 entry by read-only inspection. Mutating,
store-locked recovery may repair only an exactly bound entry and durably fsyncs
the membership file before commit/cutover. Reads of one key open only its bounded
entry and membership record and never migrate storage. There is no aggregate entry count ceiling. Authorization
listing has one exact, fail-closed residual: a single shard may return forward
pages through 8192 entries, then raises `submission_store_scan_bound`; it never
claims that tail complete. The logical entry limit remains 4 MiB, while its envelope/index have a separate
byte allowance for exact binding bytes.

Refused entries are not compacted, expired, or deleted. Exact terminal replay is
sent through the compiled Lean admission machine. Settlement acknowledgements
are immutable and exact: only `rejected:<idempotency>` settles a refusal, a
repeated exact ACK is a no-op, and a different stored ACK is a typed conflict
without a write. Legacy rejected records with no code normalize to the compiled
`rejected` code for replay and settlement. Authorization listings use bounded
cursor pages and
do not retain the process-wide submission lock between pages. A cursor carries
the store ID, generation, durable mutation revision, and a SHA-256 digest of the
normalized owner/supervisor/environment scope; a legacy or foreign-scope token
is refused,
and a change between pages fails explicitly. Index/body bytes, candidates, file counts, and retained items are bounded. A hot shard
can exceed the old 1024-file page limit: page traversal retains only the next
bounded candidate window and preserves forward pages through 8192 entries in
one shard. Asking for the next page at that known ceiling raises
`submission_store_scan_bound`, rather than returning a partial complete tail.
Damaged or incomplete scans are typed evidence, never an apparently
complete absence set, and status does not turn storage failure into a rejected
worker.

Follow-up: must close before any new guarantee beyond 8192 hot-shard refusals.

## Legacy migration

Installed writer compatibility is lazy: a mutating operation may migrate a
recognized old store while holding the exact store lock. The supported
production cutover is explicit and offline, however: operators quiesce writers
and invoke `SubmissionStore.migrate()` directly. Refusal inspection, listing,
`floor read`, and `floor status` never create or migrate a v3 store. A v2
manifest keeps its old entries directory as authority while all bound v3
entry files are prepared in a separate generation-scoped directory. A reused
transaction is normalized from the finite installed v1/v2 tables or the current
versioned `preparing`/`cutover_pending`/`committed` table. It replays exact
preparations. If authoritative source facts change before cutover, only a
revision-free uncommitted staging directory is atomically renamed and garbage-
collected. A target with revision evidence, or a committed target with a missing
manifest, is preserved byte-for-byte and reported as a conflict. The final
manifest replacement names the prepared directory.

A legacy `{"entries": ...}` file and the old settlement aggregate are inputs to
a one-way migration:

1. Validate every bounded live and archive identity. A live rejection plus an
   equivalent archive tombstone is compatible and the full live record wins;
   incompatible records fail closed.
2. Persist one private transaction record with an opaque store ID and exact
   source SHA/size facts, then create the generation-bound entry/index files.
   If authoritative v1 bytes change before commit, stale preparation is
   discarded and regenerated from the exact current bytes.
3. Preserve the immutable v1 bytes in private legacy artifacts without removing
   or overwriting the canonical aggregate. A kill after a hard link is repaired
   to a private link-free artifact before commit.
4. Atomically replace the canonical path with the complete manifest last.

Until step 4, `exec-submissions.json` remains the continuously authoritative
v1 file, and the old executable owns it. At every prepare/copy crash point it is
safe to restart with the old executable. The store transaction lock is held
across preparation and switch; an old writer using the same lock cannot race the
replacement. Once the manifest is committed, old aggregate code parses neither
an entry aggregate nor a transport authorization and fails closed. A crash
before or after the last replacement therefore exposes exactly one authority,
never an absent canonical path. The transaction and legacy artifacts provide
exact recovery; unrelated launches do not need to exist.

## Operational risk

Migration is deliberately global before the first post-install use because a
manifest cannot commit until every legacy identity has exact prepared files. The
source remains byte-preserving throughout. Recognized writer temporary names
are cleaned under the lock while unrelated names remain visible as corruption.
Disk-full, quota, copy, replacement, corrupt-source, unsafe-path, and
identity-conflict failures are typed and leave
the exact canonical bytes available for retry. No network submission or
authorization decision is allowed while preparation is incomplete.

Operational cutover/rollback statement: quiesce every old/new writer, stop the
old daemon, invoke `SubmissionStore.migrate()` once, verify the v3 manifest, and
start only the new daemon. Before the canonical v3 manifest is written, a
failure can retain the exact preserved v1/v2 bytes and retry offline. Rollback
cannot restore old bytes after any v3 write has become available to a writer:
newer admission and settlement state may then exist only in the v3 generation,
so rollback requires explicit replay/reconciliation of that newer state. Never
restart an old daemon merely from an old aggregate backup after a v3 write. The
operation is offline and must never run concurrently with install or daemon
startup.
