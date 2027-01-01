# Decisions: calcify-dtz.6 (Editing a live chore)

This file ranks below the [design](../../design/2026-11-21-caldav-storage.md),
the [phase plan](../../plans/phase-5/README.md) and the
[epic plan](../../plans/phase-5/calcify-dtz.6.md).

## Accepted as is

- `preview` in `src/calcify/model/schedules.py` asks for each date twice: once with the chore's due rule, and once with `SameDay()` to learn the moment the instance was for. The second search is the price of holding no date rule of its own (epic plan 2.1). Taking the moment from the first answer would make `preview` know which schedules count from the day alone and which from a time, which is what `first_occurrence` and `next_occurrence` are for. The cost is CPU only, the route runs in a thread, and it is seconds only for a pattern whose first date is centuries before `day`. A comment at the call says so. A later split of the point search from the due rule inside `calcify.model.schedules` is the way to one search, not a branch in `preview`. (decided by triage, 2027-01-01)
- `POST /api/schedules/preview` answers 422 when `day` is in the years 1900 to 2199 but a calendar pattern without `starts` has its first date after 2199, such as `FREQ=MONTHLY;BYMONTHDAY=1` from 2199-12-31. `preview` fills the first date in with `started` (epic plan 2.1), which raises `UnwritableTask` for a first date a schedule can't have, and a Start of such a template on that day is refused the same way. The preview shows what a Start would give, so it is refused too, and gives no empty list. S1 criterion 11 is about `day` itself: 2199-12-31 is taken for every schedule that has a first date to give. `tests/test_api_schedules.py` has the case as "no first date to give". (decided by triage, 2027-01-01)

## Deferred

## Rework agreed

- The years a first date may be in have one name, `START_YEARS` in `src/calcify/model/pattern.py`, a file S1 (calcify-dtz.6.1) changes beyond its file list. `check_pattern` refuses a `starts` outside it, and the bounds of `SchedulePreviewRequest.day` in `src/calcify/api/schemas.py` are built from it, as the epic plan (section 4) says the years of `day` are those of `starts`. (decided by triage, 2027-01-01)
- `test_a_preview_ends_before_the_year_10000` in `tests/test_schedules.py` has both ways a list ends (epic plan 2.1): an `OverflowError`, from an after-completion schedule whose schedule date or due date passes 9999, and a calendar pattern with no point left. The calendar case is `FREQ=YEARLY;INTERVAL=300` from 2000-01-01 previewed on 9000-01-01, which searches few points; a daily pattern that far from its first date takes many seconds. Each case compares the whole list of pairs. (decided by triage, 2027-01-01)

## Review-pass rules

- A test of `preview` compares the whole list of pairs, schedule date and due date, not its first and last entries. (decided by triage, 2027-01-01)
