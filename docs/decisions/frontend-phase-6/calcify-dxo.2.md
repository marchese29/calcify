# Decisions: calcify-dxo.2, E6.2 Dashboard list

## Accepted as is

## Deferred

## Rework agreed

- The store of the day and the finished tasks (`web/src/live/today.ts`) calls its listeners through the same `tell` as the live store, which lives in `web/src/live/listeners.ts`. What a listener throws goes to `reportError`, and stops neither the other listeners nor the request for finished tasks that follows. Two stores side by side behave the same when a listener throws. (decided by triage, 2027-01-01)
- The wait before a retry comes from one function, `retryWait(failures)` in `web/src/live/store.ts`. The stream's retries and the finished tasks' retries both call it, and neither indexes `RETRY_MS` itself. (decided by triage, 2027-01-01)
- `web/src/live/today.ts` holds the household together with the day and the finished tasks as one value that is there or absent as a whole. Absence is checked once where the store is entered (the live store's two listeners, the visibility handler, a timer firing, an answer arriving), and no `!` asserts it further in. `getState` still returns the same object until the day or the finished tasks change, and a change of the household alone tells no listener. (decided by triage, 2027-01-01)

## Review-pass rules
