# Decisions: calcify-dtz.6 (Editing a live chore)

This file ranks below the [design](../../design/2026-11-21-caldav-storage.md),
the [phase plan](../../plans/phase-5/README.md) and the
[epic plan](../../plans/phase-5/calcify-dtz.6.md).

## Accepted as is

- `preview` in `src/calcify/model/schedules.py` asks for each date twice: once with the chore's due rule, and once with `SameDay()` to learn the moment the instance was for. The second search is the price of holding no date rule of its own (epic plan 2.1). Taking the moment from the first answer would make `preview` know which schedules count from the day alone and which from a time, which is what `first_occurrence` and `next_occurrence` are for. The cost is CPU only, the route runs in a thread, and it is seconds only for a pattern whose first date is centuries before `day`. A comment at the call says so. A later split of the point search from the due rule inside `calcify.model.schedules` is the way to one search, not a branch in `preview`. (decided by triage, 2027-01-01)
- `POST /api/schedules/preview` answers 422 when `day` is in the years 1900 to 2199 but a calendar pattern without `starts` has its first date after 2199, such as `FREQ=MONTHLY;BYMONTHDAY=1` from 2199-12-31. `preview` fills the first date in with `started` (epic plan 2.1), which raises `UnwritableTask` for a first date a schedule can't have, and a Start of such a template on that day is refused the same way. The preview shows what a Start would give, so it is refused too, and gives no empty list. S1 criterion 11 is about `day` itself: 2199-12-31 is taken for every schedule that has a first date to give. `tests/test_api_schedules.py` has the case as "no first date to give". (decided by triage, 2027-01-01)
- `CopiedField`, `changed_fields` and `changes_of` in `src/calcify/model/instances.py` each spell out the five names of `Copied`. Going over `fields(Copied)` with `getattr`, as `codec/writing.py` does, would give plain strings where `frozenset[CopiedField]` is wanted, and need a `cast`. The lists keep the names typed, and `tests/test_instances.py` loops over `fields(Copied)` to fail when a name is missing from one. (decided by triage, 2027-01-01)
- S2 (calcify-dtz.6.2) changes one assertion in `tests/reactor/test_applying_edits.py`, a file outside its file list: after an Update action and a title edit, in either order, the instance keeps the Update's priority. The old assertion fixed the copy-all rule that S2 removes (phase plan 1.7). (decided by triage, 2027-01-01)

## Deferred

## Rework agreed

- The years a first date may be in have one name, `START_YEARS` in `src/calcify/model/pattern.py`, a file S1 (calcify-dtz.6.1) changes beyond its file list. `check_pattern` refuses a `starts` outside it, and the bounds of `SchedulePreviewRequest.day` in `src/calcify/api/schemas.py` are built from it, as the epic plan (section 4) says the years of `day` are those of `starts`. (decided by triage, 2027-01-01)
- `test_a_preview_ends_before_the_year_10000` in `tests/test_schedules.py` has both ways a list ends (epic plan 2.1): an `OverflowError`, from an after-completion schedule whose schedule date or due date passes 9999, and a calendar pattern with no point left. The calendar case is `FREQ=YEARLY;INTERVAL=300` from 2000-01-01 previewed on 9000-01-01, which searches few points; a daily pattern that far from its first date takes many seconds. Each case compares the whole list of pairs. (decided by triage, 2027-01-01)
- A rewrite sets an instance's due date and the alarm that comes or goes with it in one named function, `_with_due` in `src/calcify/reactor/actions.py`: the first three rows of the alarm table in epic plan 2.2. The rows for an edit that changed the alarm stay in `_updated`. `rewritten` is then two steps, the due date and the changed fields, and S4's date rules go into what works out the due date, not around the alarm. (decided by triage, 2027-01-01)
- Each row of the alarm table in `test_a_schedule_edit_sets_the_alarm_with_the_due_date` that starts with an alarm starts with another client's, `THEIR_ALARM`, the row that takes the due date away included (S2 criterion 3). (decided by triage, 2027-01-01)
- `rewrites` in `src/calcify/reactor/actions.py` resolves the waiting rewrites of the edited template to the tasks they would now write once, before it goes over the open instances, and a new write takes the place of every one that belongs to its instance: `Write.replaces` names all of them. Several can belong to one task, because a waiting rewrite is found by list and UID and else by UID alone (epic plan 2.3), and the copy can hold a UID in two lists until one goes away. The new write has the fields of all of them, and the due date of the last in waiting order that has one unless the edit works out another. A test has the UID in two lists, one of which goes away while both writes wait (S3 criterion 3). (decided by triage, 2027-01-01)
- `test_a_second_edit_merges_after_the_instance_moved_list` in `tests/reactor/test_applying_edits.py` counts the tries of the pass after the second edit, so it fails when two writes wait for the moved instance (S3 criterion 6). (decided by triage, 2027-01-01)
- A test in `tests/reactor/test_applying_edits.py` has a write fail after an edit saved a first date, and shows that later tries change neither the first date nor the due date the edit worked out (S3 criterion 8). (decided by triage, 2027-01-01)

## Review-pass rules

- A test that claims two edits merge into one waiting write tells one waiting write from two, by the tries of the next pass or by a date that must never be written, not by the final values alone. (decided by triage, 2027-01-01)
- A test of `preview` compares the whole list of pairs, schedule date and due date, not its first and last entries. (decided by triage, 2027-01-01)
- A comment in a test names what it is about and does not lean on the comment of the test before it. (decided by triage, 2027-01-01)
