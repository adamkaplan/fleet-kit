# Swarm v3 operator surface

The Swarm v3 operator surface lets a person look at a swarm of agent seats working on one project, ask it a question, and launch one. It has three parts, built in slices:

- `tools/swarm_contract.py` (slice A, this one): pure functions that turn floor-acp answers into normalised data and operator text, and build the launch body. No I/O.
- Slice B (queued): the operator commands and a client. It is a consumer of `tools/swarm_contract.py`.
- Slice C: the Fleet HUD Swarm panel. It is also a consumer of `tools/swarm_contract.py`.

`tests/switchboard/mock_floor_acp.py` is a test double that serves the contract below, so the module and later slices can be checked without the live service.

## Assumed floor-acp contract (to be confirmed against the live service)

> **ASSUMED.** Nothing in this repository defines floor-acp's HTTP contract; floor-acp is an external binary. What follows is the contract as assumed from the owner's brief. It is not confirmed.

**Board.** `GET <floor-acp>/board/<project>`, optionally `?limit=N&kind=...`, answers `{entries: [...]}`. An entry is `{id, kind, text, author?, created_at?, refs?}`; `kind` is one of `obs`, `ruled_out`, `claim`, `done`. This line is the one definition of the kinds; a test fails if the module's list differs from it. A body that is neither `{entries: [...]}` nor a list is an error, not an empty board.

**BTW.** `POST <floor-acp>/btw` with `{project, question}` answers `{known: bool, domain_confidence: 0..1, answer: str, citations: [{source, ref?, quote?}]}`. A body that is not a JSON object is an error, not a "does not know" answer.

**Launch.** `POST <floor-acp>/swarm` with `{project, seats: [{id, role?, task?}]}` answers `{swarm_id, seats: [...]}`.

## Open questions for the owner

- What is the base URL of floor-acp, and what authentication does it need?
- How does a Mac reach an in-cluster floor-acp? Probably a switchboard proxy route like `floor status`; not decided.
- What are the real paths and field names? Everything above is a guess until answered.

## Planned commands and panel

- `fleet-switchboard swarm board <project>` prints the board, newest first, with a count per kind.
- `fleet-switchboard swarm btw <project> "<question>"` prints whether the swarm knows, its confidence, the answer and its citations.
- `fleet-switchboard swarm launch --seats N` builds the launch body for N seats and sends it.
- The Fleet HUD Swarm panel shows the same board and counts, read through the same module.

The panel's data file, its fields and its layout are specified once, in the Swarm panel section of docs/fleet-hud.md.

## Changing the contract

Change this document first. Then change `tools/swarm_contract.py` and `tests/switchboard/mock_floor_acp.py` together, so the module and the mock never disagree with the document.
