# Wireframe boards

`boards/` is the repo's copy of the "Calcify front end wireframes" boards, from
the design tool they were drawn in. They are the layout the front-end reviewers
compare screens with. They are a copy: do not edit, reformat or re-render them
here.

## Two kinds of file

Each board has two files with the same name.

- `<name>.png`, the picture: what the board looks like when opened in the design
  tool, at twice the board's size. Use it to compare a screen by eye.
- `<name>.dc.html`, the board file: use it for exact sizes, spacing and text.
  Opened directly in a browser it shows unfilled placeholders, because the
  design tool's helper script (`support.js`) is not in the repo.

## Reading the pictures

1. The `new-chore-*` boards work out their dates from the day the picture was
   made (31 Dec 2026), so those dates are not part of the design.
2. The `task-*` boards label the nav item "New", where the dashboard and chore
   list boards say "New chore". The boards disagree, and this file does not pick
   one.
3. Sample data differs between boards, for example the due date of "Replace HVAC
   filter".
4. Long lists run past the bottom of the frame because they scroll. Each picture
   shows the top of the scroll.
5. `duo-outer-upright` has a designer's note inside the frame that is not app
   text.
6. Each picture is the one state the board opens in. States reached by tapping
   are not pictured.

## Boards

Sizes are the board's; the picture is twice that. "Duo" marks a Foldable (Duo)
layout: inner is the unfolded screen, outer the folded one. `Main` is not an
index: it is the iPhone dashboard.

| Board | Shows | Size | Duo |
| --- | --- | --- | --- |
| `Main` | Dashboard with the Household tab selected | 393x852 | No |
| `iphone-mine` | Dashboard with the Mine tab selected | 393x852 | No |
| `iphone-swipe` | Dashboard with a card swiped to Done | 393x852 | No |
| `iphone-postpone` | Dashboard's "Postpone or skip" sheet | 393x852 | No |
| `iphone-blocked` | Dashboard's "Blocked" sheet | 393x852 | No |
| `iphone-handoff` | Dashboard's "Who's doing it?" sheet | 393x852 | No |
| `duo-inner-portrait` | Dashboard, Household | 626x890 | Yes |
| `duo-inner-landscape` | Dashboard beside the selected task | 890x626 | Yes |
| `duo-outer-upright` | Dashboard with the nav down the right side | 466x678 | Yes |
| `duo-outer-sideways` | Dashboard with the nav down the left side | 678x466 | Yes |
| `duo-p-mine` | Dashboard with the Mine tab selected | 626x890 | Yes |
| `duo-p-swipe` | Dashboard with a card swiped to Done | 626x890 | Yes |
| `duo-p-postpone` | Dashboard's "Postpone or skip" sheet | 626x890 | Yes |
| `duo-p-blocked` | Dashboard's "Blocked" sheet | 626x890 | Yes |
| `duo-p-handoff` | Dashboard's "Who's doing it?" sheet | 626x890 | Yes |
| `task-view-oneoff` | Task view of a one-off task not yet started | 393x852 | No |
| `task-view-progress` | Task view of a chore's task in progress | 393x852 | No |
| `task-view-blocked` | Task view of a blocked task | 393x852 | No |
| `task-view-pick` | Task view's "Who's doing it?" sheet | 393x852 | No |
| `task-view-duo-portrait` | Task view of a blocked task | 626x890 | Yes |
| `task-view-duo-landscape` | Dashboard beside the view of a task in progress | 890x626 | Yes |
| `task-new-choice` | "What are you making?" sheet: just once or repeats | 393x852 | No |
| `task-form` | New one-off task form | 393x852 | No |
| `task-due` | New task's "When is it due?" sheet | 393x852 | No |
| `task-who` | New task's "Who's doing it?" sheet | 393x852 | No |
| `task-added` | Dashboard with the new one-off task on it | 393x852 | No |
| `chores-list` | All chores, grouped by running, on demand and not running | 393x852 | No |
| `chores-list-swipe` | All chores with a card swiped to "Do one now" | 393x852 | No |
| `chores-duo-p-list` | All chores | 626x890 | Yes |
| `chores-duo-p-page` | Chore page of a running chore | 626x890 | Yes |
| `chores-duo-p-swipe` | All chores with a card swiped to "Do one now" | 626x890 | Yes |
| `chores-duo-landscape` | All chores beside the selected chore's page | 890x626 | Yes |
| `chore-page-running` | Chore page of a running chore | 393x852 | No |
| `chore-page-stopped` | Chore page of a chore that is not running | 393x852 | No |
| `chore-page-ondemand` | Chore page of an on-demand chore | 393x852 | No |
| `chore-page-start` | "When does it start?" sheet for starting a stopped chore | 393x852 | No |
| `edit-chore` | Edit chore, before any change | 393x852 | No |
| `edit-chore-apply` | Edit chore with changes that also apply to the open task | 393x852 | No |
| `edit-chore-keep` | Edit chore with changes that leave the open task as it is | 393x852 | No |
| `new-chore-filled` | New chore form, filled in | 393x852 | No |
| `new-chore-kinds` | "How does it repeat?" sheet | 393x852 | No |
| `new-chore-elapsed` | Repeat interval for "After it's done" | 393x852 | No |
| `new-chore-cal-dom` | On the calendar: day of month | 393x852 | No |
| `new-chore-cal-wom` | On the calendar: weekday of month | 393x852 | No |
| `new-chore-cal-quarterly` | On the calendar: day of month, every 3 months | 393x852 | No |
| `new-chore-starts` | "When does it start?" sheet | 393x852 | No |
| `new-chore-due` | "When is it due?": some time after it starts | 393x852 | No |
| `new-chore-due-none` | "When is it due?": no deadline | 393x852 | No |
| `new-chore-who-single` | "Done by" with one person | 393x852 | No |
| `new-chore-who-turns` | "Done by" with people taking turns | 393x852 | No |
| `new-chore-more` | More options: list and custom rules | 393x852 | No |
