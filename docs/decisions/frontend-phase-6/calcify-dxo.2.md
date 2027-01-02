# Decisions: calcify-dxo.2, E6.2 Dashboard list

## Accepted as is

- `web/src/TaskCard.test.tsx` does not assert which style a late due label or the signed-in member's circle gets. Whether a label is late and whether a circle is the member's own are decided in `web/src/dashboardView.ts` and tested there. Which class draws them could only be asserted by class name, which is the "Asserting on markup" smell, so the dark pill and the dark circle are checked by looking at the running app. (decided by triage, 2027-01-01)
- With no open task and something done today, S2 alone shows the heading and nothing under it: no group and no "Nothing to do." The epic plan's S3, acceptance 8, settles that only Done today shows in this state, and S3 adds that group. S2 puts no text of its own there. (decided by triage, 2027-01-01)

## Deferred

## Rework agreed

- The store of the day and the finished tasks (`web/src/live/today.ts`) calls its listeners through the same `tell` as the live store, which lives in `web/src/live/listeners.ts`. What a listener throws goes to `reportError`, and stops neither the other listeners nor the request for finished tasks that follows. Two stores side by side behave the same when a listener throws. (decided by triage, 2027-01-01)
- The wait before a retry comes from one function, `retryWait(failures)` in `web/src/live/store.ts`. The stream's retries and the finished tasks' retries both call it, and neither indexes `RETRY_MS` itself. (decided by triage, 2027-01-01)
- `web/src/live/today.ts` holds the household together with the day and the finished tasks as one value that is there or absent as a whole. Absence is checked once where the store is entered (the live store's two listeners, the visibility handler, a timer firing, an answer arriving), and no `!` asserts it further in. `getState` still returns the same object until the day or the finished tasks change, and a change of the household alone tells no listener. (decided by triage, 2027-01-01)
- The Dashboard's state module is `web/src/dashboardView.ts`, with its tests in `web/src/dashboardView.test.ts`. No two modules in `web/src` have names that differ only by letter case, as a checkout on a case-insensitive filesystem cannot tell their imports apart. (decided by triage, 2027-01-01)
- The muted line of text that a screen shows in place of its content ("Loading…", "Nothing to do.", "This screen is not there yet.") is `.note` in `web/src/Note.module.css`, shared as `Button.module.css` is. A screen does not import `Frame.module.css`. (decided by triage, 2027-01-01)
- The day change is tested in two halves. `web/src/live/today.test.ts` shows, with a clock the test sets, that the store's day moves at the household's midnight. `web/src/App.test.tsx` shows that when the store's day moves, a card on screen changes its group and due label; its stand-in store moves the day, and it runs no clock, as the real store is App's neighbor. (decided by triage, 2027-01-01)
- `Card` in `web/src/dashboardView.ts` is a union over its `mark`: an open card ('To do', 'In progress', 'Blocked') may have `needs` and `due`, and a done card ('Done') has a required `finishedAt` and neither of the others. Both share the key, title and assignee. A done card with a due label or a "Needs:" line, a done card with no time, and an open card with a finish time do not type-check, so `TaskCard` cannot draw one. (decided by triage, 2027-01-01)
- A test named for a rule uses data that only that rule orders correctly. The done-task title test in `web/src/dashboardView.test.ts` has titles that a case-sensitive comparison puts in a different order ('apple', 'Banana', 'cherry'). (decided by triage, 2027-01-01)
- The table of groups in `dashboardOf` (`web/src/dashboardView.ts`) says which group is cut: the Coming up row carries a `limit`, which is `COMING_UP_CUT` until Coming up is opened, and no other row has one. The step that makes headings applies whatever limit a row has and compares no group name, so a reworded group cannot silently lose its cut. (decided by triage, 2027-01-01)
- A `Group` that a component test hands to `Dashboard` or `Frame` is one that `dashboardOf` could give. A cut group is Coming up, with three cards that have due labels, a heading that counts the whole group and a button for the rest; no test cuts another group or has a heading that disagrees with its cards and button. (decided by triage, 2027-01-01)
- `web/src/App.test.tsx` builds a whole `Task` in one place, `dueOn(uid, due)`, which sits at the top of the file with the other shared helpers. No test there writes the fields out again. (decided by triage, 2027-01-01)
- A row of a test table carries its expected values as literals, and the test's name shows what tells the rows apart. The "three tasks or fewer" table in `web/src/dashboardView.test.ts` spells out 'Coming up · 1' and 'Coming up · 3'. (decided by triage, 2027-01-01)

## Review-pass rules
