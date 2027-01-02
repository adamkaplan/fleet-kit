# Submission store format

`SubmissionStore` is a thin filesystem shell around the compiled Lean admission
machine. The authoritative policy decision still comes from
`exec.admission_step`; Python only maps an exact domain key to a file, validates
its bound and binding, and commits the resulting bytes.

## Current generation

The canonical path is a small `submission-store.v2` manifest. It binds one
opaque store ID, generation, and exact absolute base path to every entry. Each
domain key is hashed with SHA-256 into a sharded `*-entries/` directory and a
separate exact membership index. The envelope, index, hash path, shard, store ID,
generation, and base namespace must agree. An indexed but absent entry is a
`missing_submission_entry` integrity failure, never first use. Reads of one key
open only its bounded entry and membership record. There is no aggregate entry
count ceiling; the removed 8192-file ceiling is not a list omission mode.

Refused entries are not compacted, expired, or deleted. Exact terminal replay is
sent through the compiled Lean admission machine. Settlement acknowledgements
are immutable: a repeated identical ACK is a no-op and a different ACK is a typed
conflict without a write. Authorization listings use bounded cursor pages and
do not retain the process-wide submission lock between pages. A damaged candidate
or bounded scan failure is reported as integrity/incomplete evidence rather than
an apparently complete absence list.

## Legacy migration

A legacy `{"entries": ...}` file and the old settlement aggregate are inputs to
a one-way migration:

1. Validate every bounded live and archive identity. A live rejection plus an
   equivalent archive tombstone is compatible; incompatible records fail closed.
2. Persist one private transaction record with an opaque store ID and exact
   source SHA/size facts, then create the generation-bound entry/index files.
3. Preserve the immutable v1 bytes in private legacy artifacts without removing
   or overwriting the canonical aggregate. Compatible old artifacts are reused.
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
source remains byte-preserving throughout. Disk-full, quota, copy, replacement,
corrupt-source, unsafe-path, and identity-conflict failures are typed and leave
the exact canonical bytes available for retry. No network submission or
authorization decision is allowed while preparation is incomplete.

Operational cutover/rollback statement: quiesce every old/new writer, stop the
old daemon, invoke `SubmissionStore.migrate()` once, verify the v2 manifest, and
start only the new daemon; if verification fails, keep the service stopped,
restore the preserved v1 canonical bytes from the validated legacy artifact,
remove no v2 migration files, and start the old daemon only after the canonical
v1 SHA/size matches the saved transaction fact. The operation is offline and
must never be run concurrently with install or daemon startup.
