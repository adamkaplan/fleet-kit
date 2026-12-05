# Swarm v3 operator surface

The Swarm v3 operator surface lets a person look at a swarm of agent seats working on one project, ask it a question, and launch one. It has three parts, built in slices:

- `tools/swarm_contract.py` (slice A): pure functions that turn floor-acp answers into normalised data and operator text, and build the launch body. No I/O.
- `tools/swarm_cli.py` (slice B): the `fleet-switchboard swarm` commands and a urllib client. It is a consumer of `tools/swarm_contract.py`.
- Slice C: the Fleet HUD Swarm panel. It is also a consumer of `tools/swarm_contract.py`.

`tests/switchboard/mock_floor_acp.py` is a test double that serves the contract below, so the module and later slices can be checked without the live service.

## Assumed floor-acp contract (to be confirmed against the live service)

> **ASSUMED.** Nothing in this repository defines floor-acp's HTTP contract; floor-acp is an external binary. What follows is the contract as assumed from the owner's brief. It is not confirmed.

**Board.** `GET <floor-acp>/v1/board/<project>/read`, optionally `?limit=N&kind=...`, answers `{entries: [...]}`. An entry is `{id, kind, text, author?, created_at?, refs?}`; `kind` is one of `obs`, `ruled_out`, `claim`, `done`. This line is the one definition of the kinds; a test fails if the module's list differs from it. A body that is neither `{entries: [...]}` nor a list is an error, not an empty board.

**BTW.** `POST <floor-acp>/v1/btw` with `{project, question}` answers `{known: bool, domain_confidence: 0..1, answer: str, citations: [{source, ref?, quote?}]}`. A body that is not a JSON object is an error, not a "does not know" answer.

The board read route and the btw route are confirmed by a live cluster proof (the earlier `/board/<project>` and `/btw` paths answered 404). The HTTP method and the parameters of the read route are still UNVERIFIED. Other board routes, `/v1/board/<project>/*`, exist but are not used yet. All paths live in the `ROUTES` table at the top of `tools/swarm_cli.py`.

**Launch (route UNVERIFIED).** The launch path is still ASSUMED and has not been checked against the live service: `POST <floor-acp>/swarm` with `{project, seats: [{id, role?, task?}]}` answers `{swarm_id, seats: [...]}`.

## Open questions for the owner

- What is the base URL of floor-acp, and what authentication does it need?
- How does a Mac reach an in-cluster floor-acp? Probably a switchboard proxy route like `floor status`; not decided.
- Which method and parameters does `/v1/board/<project>/read` take, and what is the launch route?
- What are the real paths and field names? Everything above is a guess until answered.

## Commands

`fleet-switchboard swarm ...` passes its arguments to `tools/swarm_cli.py`. No daemon is started.

- `swarm board <project> [--limit N] [--kind K]` sends `GET <base>/v1/board/<project>/read?limit=N&kind=K` and prints the board, newest first, with a count per kind. It also writes the state file.
- `swarm btw <project> "<question>"` sends `POST <base>/v1/btw` with exactly `{project, question}` and prints whether the swarm knows, its confidence, the answer and its citations.
- `swarm launch --seats N [--project P] [--role R]...` builds the body with `build_launch_spec` (seats `seat-1`..`seat-N`; the Nth `--role` is the role of seat N; the project defaults to `default`), sends `POST <base>/swarm` (UNVERIFIED route), prints `swarm_id: <id>` and one `seat: <id>` line per seat, and writes the state file.

**Environment.** `FLOOR_ACP_URL` is required: an `http` or `https` URL with no user info, query or fragment; a trailing slash is dropped. `FLOOR_ACP_TOKEN` is optional; when set it is sent as `Authorization: Bearer <token>`. That header is **ASSUMED**, like the rest of the contract (see the open questions). The token is never printed, never put in an error message and never written to the state file. A request times out after 10 seconds and a response over 256 KiB is refused.

**Exit codes.** `0` success. `2` a usage error, `FLOOR_ACP_URL` unset (one line: `swarm: FLOOR_ACP_URL is not set (see docs/swarm.md, open questions)`) or not an acceptable URL. `1` any other failure, as one line `swarm: <what failed> (<status or error type>)`: an HTTP error, no connection, a timeout, a body that is not JSON or not the expected shape, or bad launch arguments. A 404 prints `swarm: not available on this floor-acp (<METHOD> <path>)`, for example `(GET /v1/board/widget-api/read)`, with no host and no token. A `<project>` must match `[A-Za-z0-9_.-]{1,64}`; anything else is a usage error before any request. There is never a traceback.

**State file.** `board` and `launch` write `state/swarm.json` in the switchboard state directory (mode 0600, atomic). The Fleet HUD Swarm panel reads it. A failed write is one warning line on stderr and never fails the command.

`board` replaces `board` and `counts` and keeps the `seats` of an earlier file for the same project. `launch` replaces `seats` and keeps `board` and `counts` of an earlier file for the same project.

The fields of the file (project, fetched_at, seats, board, counts) and the panel layout are specified once, in the Swarm panel section of docs/fleet-hud.md.

## Changing the contract

Change this document first. Then change `tools/swarm_contract.py` and `tests/switchboard/mock_floor_acp.py` together, so the module and the mock never disagree with the document.
