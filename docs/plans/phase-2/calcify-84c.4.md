# E2.4 Assignment and claiming: epic plan

Epic: `calcify-84c.4` (lane Domain). Date: 2026-12-29.

This epic writes the one assignment rule, `assign`, in a new
`calcify.model.assignment`. The epic closes when that is merged (phase plan,
section 3). Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md). It is planned against `origin/main` at
`be204b3`, which has the contract story. `docs/decisions/phase-2/` does not
exist yet, so no decision binds this plan.

## 1. Stories

One story.

| Key | Story | Track | Stacked on |
| --- | --- | --- | --- |
| S1 | Add the assignment rule to the model | full | main |

The track is full although the change is small. `assign` is the only place the
rule "an assignee set through calcify must be a current member" is written, and
this pull request is the only review it gets before E2.2 builds on it.

**Files.** New files only, so nothing here can conflict with the harness unit,
which runs beside this epic:

- `src/calcify/model/assignment.py`
- `tests/test_assignment.py`

The story does not touch `tests/test_model.py`, `tests/support/`, or any module
outside `calcify.model`.

## 2. What the breakdown lists, and where each part lives

| Breakdown line | Where it is done |
| --- | --- |
| Read and write `X-CALCIFY-ASSIGNEE` [4.2] | Already merged in phase 1. `codec/reading.py` and `codec/writing.py` handle the property, and `tests/codec/test_decode.py` and `tests/codec/test_write.py` cover setting, changing and clearing it. Nothing to do here |
| Show an unknown member as unknown [3.1] | The id goes on the wire unchanged and the client compares it with the members it holds (phase plan 1.3). No server code. E2.2 tests that the id is passed through |
| Claiming is a `PATCH` that sets yourself as assignee [6.3] | The route is E2.2's. Its handler calls `assign` inside the callable it gives `TaskWriter.change`, so a stale ETag is refused (412) before `assign` runs. E2.2's plan carries those criteria |
| The rule for who may be an assignee | S1, below |

## 3. Interface

Exactly as the phase plan fixes it (1.1):

```python
class UnknownMember(ValueError):
    """The assignee is not a current member."""


def assign(task: Task, assignee: MemberId | None, members: Collection[Member]) -> Task: ...
```

## 4. S1: Add the assignment rule to the model

**Rules.**

- `assign` returns the task with `assignee` set to the given value. Every other
  field, the ETag included, is as it was. `None` unassigns.
- It raises `UnknownMember` when `assignee` is not `None` and no member in
  `members` has that id. The message names the id.
- The match is on `Member.id` as an exact string. It is never matched against a
  member's name, and case is not folded.
- It never reads the task's current assignee. So:
  - A task assigned to someone else can be taken [6.3].
  - A task whose assignee is unknown can be reassigned or unassigned.
  - Setting an unknown id raises even when the task already carries that id. A
    `PATCH` that leaves `assignee` out never calls `assign`, so an unknown
    assignee is kept until someone changes it [3.1].
- It never reads the task's status. Refusing a finished task is `WrongStatus`,
  which belongs to the write path and E2.2's handlers, not to this rule.
- When the task already has the given assignee and that member is current, the
  result equals the task. `TaskWriter.change` relies on this to write nothing
  (phase plan 1.2).
- `members` is whatever the caller holds as current. A removed member is not in
  it, so their id raises. An empty collection is allowed: every id then raises
  and `None` still works.
- The module imports only the standard library and `calcify.model`, as the rest
  of the model does.

**Acceptance criteria.** Each is a test in `tests/test_assignment.py`, on plain
values with no I/O.

1. Assigning an unassigned task to a current member returns a task whose
   `assignee` is that id.
2. The returned task equals the given one with only `assignee` replaced. The
   test builds a task with every field set, so a dropped field fails it.
3. `assign(task, None, members)` returns the task unassigned, when the task was
   assigned to a current member.
4. An id that names no member raises `UnknownMember`, and the id is in the
   message.
5. `UnknownMember` is a `ValueError`.
6. A task assigned to one current member can be assigned to another.
7. A task whose assignee names no member can be assigned to a current member,
   and can be unassigned.
8. Assigning an unknown id to a task that already carries that same id raises
   `UnknownMember`.
9. A member's name is not an id: with `Member('dana', 'Dana B')`, assigning
   `'Dana B'` raises, and so does `'Dana'`.
10. With no members, any id raises and `None` returns the task unassigned.
11. Assigning a task to the member it already has returns a task equal to the
    one given.
12. A completed task and a cancelled task are assigned the same way as an open
    one: `assign` does not raise for status.
13. `members` may be any collection: the same call works with a tuple, a list
    and a frozenset of members.

**Checks.** The scoped checks and end gates in `.claude/review-loop.md`. The
Stalwart gate does not apply: nothing here touches CalDAV.

## 5. Not in this epic

- The `POST` and `PATCH` handlers that call `assign`, the 422 for
  `UnknownMember`, and the order of refusals. E2.2.
- Where the current members come from. E2.2 reads them from the database
  through the `Context`.
- Rotation, the next member after the previous instance's assignee [6.3].
  Phase 3.
