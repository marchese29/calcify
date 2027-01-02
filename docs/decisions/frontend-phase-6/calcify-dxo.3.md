# Decisions: calcify-dxo.3, E6.3 Dashboard on the folded Duo

## Accepted as is

## Deferred

## Rework agreed

- S3: the top bar's row is `--tap-min` high on every screen at every size. At 600px wide or more the tabs' border does not add to the row's height: the group keeps its border and each tab stays `--tap-min` high, and the group's block margin is minus `--border`. The heading's row is not made taller on the other screens, which stay as S2 left them (epic plan, S3 criterion 10). (decided by triage, 2027-01-01)
- S3: the placement of the filter button and the tabs in the top bar stays in `DashboardControls.module.css`, because the Dashboard is the only screen that fills the bar's slots and the epic plan lists both stylesheets for the top bar. `.bar` in `Frame.module.css` carries a comment that what is put in the bar places itself. A second screen that fills a slot moves the placement into Frame. (decided by triage, 2027-01-01)

## Review-pass rules
