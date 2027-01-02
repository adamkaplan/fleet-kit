# Submission store format

`SubmissionStore` is a thin filesystem shell around the compiled Lean admission
machine. The authoritative policy decision still comes from
`exec.admission_step`; Python only maps an exact domain key to a file, validates
its bound and binding, and commits the resulting bytes.

## Current generation

The original path is now a small `submission-store.v2` manifest. Each exact
domain key is hashed with SHA-256 into a sharded `*-entries/` directory. The
entry envelope contains both the full domain key and the exact admission record,
so a wrong path or hash is refused. Reads of one key open only its one bounded
regular file. Per-file size, path type, permissions, JSON depth, and domain-key
bytes are bounded; there is no global entry or aggregate-byte limit.

Refused entries are not compacted, expired, or deleted. The durable state file
continues to be authoritative for exact replay and settlement acknowledgement.
Authorization listings use bounded cursor pages. A page that reaches the scan
bound fails closed rather than presenting a partial list as complete.

## Legacy migration

A legacy `{"entries": ...}` file and the old settlement aggregate are inputs to
a one-way migration:

1. Validate the bounded legacy sources and preserve each exact identity.
2. Atomically create missing exact entry files. Existing migration files must
   match byte-for-byte at the record-object level or migration fails closed.
3. Rename the validated aggregate sources to private legacy artifacts.
4. Atomically commit the v2 manifest, after which legacy artifacts are never
   consulted for authorization or state transitions.

A crash before step 2 leaves the old aggregate authoritative. A crash after
step 2 retries the same exact records. A crash after step 3 finds the renamed
legacy source and completes. A crash after step 4 finds the manifest and uses
only the exact entry generation. This ordering prevents an old aggregate replay
from replacing newer per-entry state and prevents a partial migrated file from
becoming `not_submitted`.

## Operational risk

Migration is deliberately global before the first post-install use because a
manifest cannot commit until every legacy aggregate identity has a durable exact
file. The source remains byte-preserving throughout. Disk-full, quota, rename,
corrupt-source, unsafe-path, and identity-conflict failures are typed and leave
the exact source available for retry; callers must not interpret them as a new
submission. A live store close to a filesystem quota needs enough room to create
one bounded file per migrated identity before migration completes. No network
submission or authorization decision is allowed while migration is incomplete.
