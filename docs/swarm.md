# Swarm v3 operator surface

The Swarm v3 operator surface lets a person look at a swarm of agent seats working on one project, and ask it a question. It has these parts:

- `fleetkit/swarm/contract.py`: pure functions that turn floor-acp answers into normalised data and operator text. No I/O. (`tools/swarm_contract.py` is removed; nothing but tests imported it.)
- `fleetkit/swarm/client.py`: the urllib client (injectable opener and clock, `Settings` from `fleetkit.core.config`). `tools/swarm_cli.py` is a thin shim over it: the `fleet-switchboard swarm` commands and the state file.
- The Fleet HUD Swarm panel is a consumer of the state file.

`tests/switchboard/mock_floor_acp.py` is the one test double; it serves the contract below, so the module and later slices can be checked without the live service.

## Contract, PINNED to floor-acp 0.1.4

`FLOOR_ACP_PIN = "0.1.4"` (stated in `fleetkit/swarm/contract.py` and `client.py`). A change of the pin changes this section, the two modules and the mock together.

**Authentication.** The header `X-Switchboard-Auth: <token>`, the token being `FLOOR_ACP_TOKEN`. It replaces the earlier assumed `Authorization: Bearer`. Without it the service answers 401 (so does the mock).

**Routes** (exactly these; method, path, query and body are pinned by `tests/switchboard/test_fleetkit_swarm.py`):

- `GET /v1/board/<project>/read`, optionally `?limit=N&kind=K`, answers `{entries: [...]}`. An entry is `{id, kind, text, author?, created_at?, refs?}`; `kind` is one of `obs`, `ruled_out`, `claim`, `done`. This line is the one definition of the kinds; a test fails if the module's list differs from it. A body that is neither `{entries: [...]}` nor a list is an error, not an empty board.
- `POST /v1/board/<project>/append` with an entry `{kind, text, author?, refs?}`; the kind is validated client-side. Answers an object (`parse_append` keeps `{id, ok}`).
- `GET /v1/board/<project>/inspect` answers an object (`parse_inspect` keeps `{total, counts, latest_at}`).
- `POST /btw` with `{project, question}` answers `{known: bool, domain_confidence: 0..1, answer: str, citations: [{source, ref?, quote?}]}`. A body that is not a JSON object is an error, not a "does not know" answer.

**The btw path.** The owner's list names `POST /btw`; the earlier live proof named `/v1/btw`. The client holds a tuple of candidates, `BTW_PATHS = ('/btw', '/v1/btw')`, tried in order, and falls back to the next one ONLY on an HTTP 404 (any other status or error is final). In the mock `/btw` answers and `/v1/btw` is a 404 (the mock can be told to serve `/v1/btw` instead, to test the fallback). Which one the live 0.1.4 answers on is still to be confirmed.

**Launch is removed.** The unverified `POST /swarm` route and the `swarm launch` code path are gone: the 0.1.4 contract has no launch route. `fleet-switchboard swarm launch ...` prints `swarm launch: not available (the floor-acp 0.1.4 contract has no launch route)` and exits 2. `build_launch_spec` is removed with it.

## Open questions for the owner

- What is the base URL of floor-acp?
- How does a Mac reach an in-cluster floor-acp? Probably a switchboard proxy route like `floor status`; not decided.
- Which btw path does the live 0.1.4 answer on, `/btw` or `/v1/btw`? (The client tries both, in that order.)
- What are the exact field names of the append and inspect answers? The parsers are tolerant and keep only what they know.

## Commands

`fleet-switchboard swarm ...` passes its arguments to `tools/swarm_cli.py`. No daemon is started.

- `swarm board <project> [--limit N] [--kind K]` sends `GET <base>/v1/board/<project>/read?limit=N&kind=K` and prints the board, newest first, with a count per kind. It also writes the state file.
- `swarm btw <project> "<question>"` sends `POST <base>/btw` (then `/v1/btw` after a 404) with exactly `{project, question}` and prints whether the swarm knows, its confidence, the answer and its citations.
- `swarm launch ...` is not available (see above).

**Environment.** `FLOOR_ACP_URL` is required: an `http` or `https` URL with no user info, query or fragment; a trailing slash is dropped. `FLOOR_ACP_TOKEN` is sent as `X-Switchboard-Auth: <token>`. The token is never printed, never put in an error message and never written to the state file. A request times out after 10 seconds (`FLEET_TIMEOUT_S`) and a response over 256 KiB is refused.

**Exit codes.** `0` success. `2` a usage error, `FLOOR_ACP_URL` unset (one line: `swarm: FLOOR_ACP_URL is not set (see docs/swarm.md, open questions)`) or not an acceptable URL. `1` any other failure, as one line `swarm: <what failed> (<status or error type>)`: an HTTP error, no connection, a timeout, a body that is not JSON or not the expected shape. A 404 prints `swarm: not available on this floor-acp (<METHOD> <path>)`, for example `(GET /v1/board/widget-api/read)`, with no host and no token. A `<project>` must match `[A-Za-z0-9_.-]{1,64}`; anything else is a usage error before any request. There is never a traceback.

**State file.** `board` writes `state/swarm.json` in the switchboard state directory (mode 0600, atomic). The Fleet HUD Swarm panel reads it. A failed write is one warning line on stderr and never fails the command.

`board` replaces `board` and `counts` and keeps the `seats` of an earlier file for the same project.

The fields of the file (project, fetched_at, seats, board, counts) and the panel layout are specified once, in the Swarm panel section of docs/fleet-hud.md.

## Changing the contract

Change this document first. Then change `fleetkit/swarm/contract.py`, `fleetkit/swarm/client.py` and `tests/switchboard/mock_floor_acp.py` together, so the module and the mock never disagree with the document.
