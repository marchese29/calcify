# Phase 1 report: live read-only state (partial)

Phase epic: `calcify-num`. Gate run: 2026-12-29, on `main` at `f34d605`.

**The gate does not pass.** The two units the phase starts with stopped before
any of their work reached `main`, so nothing was built and the phase test does
not exist yet. This is a partial report, written so the run can be resumed from
a known state.

## What was built

Nothing merged in this run. `main` is unchanged since the phase plan commit
(`f34d605 Add the phase 1 plan`), and the runner reported no unit results.

The two starting units (plan section 3) were claimed but left no commits:

| Unit | Bead | State | Branch / worktree |
| --- | --- | --- | --- |
| E1.1 Phase contract, story 1 | `calcify-num.1.1` | in progress, no commits | `claude/calcify-num.1.1-phase-1-contract`, `.worktrees/calcify-num.1.1` (clean, at `f34d605`) |
| Phase test S1, harness helpers | `calcify-num.9` | in progress, no commits | `claude/calcify-num.9-phase-test-harness`, `.worktrees/calcify-num.9` (clean, at `f34d605`) |

Every other phase 1 unit waits on these two (plan section 3), so none started:
phase test S2 (`calcify-num.10`) and epics E1.2 to E1.8 (`calcify-num.2` to
`calcify-num.8`), none of which has stories planned yet.

## Module layout

Unchanged from before the phase; the `calcify.model` package the contract adds
does not exist yet.

```
src/calcify/
  __init__.py
  app.py            FastAPI app; mounts the api router and a hello-world root
  api/
    __init__.py     aggregates the route modules into one router
    auth.py         sign-in route stubs (still POST /auth/login)
    events.py       GET /events stub
    schemas.py      Pydantic request and response models, ids and enums defined locally
    tasks.py        task route stubs
    templates.py    template route stubs
tests/
  test_api_stubs.py stub route tests
```

## Decisions recorded by triage

None. `docs/decisions/phase-1/` does not exist: no story reached triage.

## Escalations

None. No unit escalated to Dan; both stopped without reporting.

## Design gaps noted by reviewers

None. No story reached review.

## Deferred findings

None. No bead with label `phase:1` carries a `discovered-from` link; the
`phase:1` beads are the twelve the plan created (the phase epic, its eight
child epics, `calcify-num.1.1`, `calcify-num.9` and `calcify-num.10`).

## Phase test and Stalwart

- `uv sync --locked`: passed.
- `uv run pytest phase_tests/test_phase_1.py`: **not run; the file does not
  exist** (`ERROR: file or directory not found`). It is written by phase test
  S2 (`calcify-num.10`), which waits on S1.
- Stalwart: no checks ran. Phase 1 has no Stalwart check; those belong to
  phase 0 (`calcify-3xr`), which is still open.

## Epics closed

None. No child epic of `calcify-num` has closed stories: E1.1 has one story
still in progress, and E1.2 to E1.8 have no stories planned. `calcify-num`
stays open.

## To resume

1. Find out why the two units stopped (the runner returned no unit results).
2. Check the leases on `calcify-num.1.1` and `calcify-num.9`: if no agent holds
   them, return them to open or re-run them in their existing worktrees.
3. Re-run the phase from the same state; the plan and beads need no changes.
