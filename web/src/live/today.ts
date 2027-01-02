// The household's day and the tasks done in it, which the event stream does not carry.

import { getFinishedTasks } from '../api/calls';
import type { FinishedTask, Snapshot } from '../api/types';
import { dayIn, nextDay, startOfDay } from './day';
import { sameTask } from './household';
import { tell } from './listeners';
import { retryWait, type LiveStore } from './store';

export interface Today {
  day: string;
  /** Absent until the first answer. */
  finished: FinishedTask[] | undefined;
}

export interface TodayStore {
  /** Absent before the first snapshot, and once signed out. */
  getState: () => Today | undefined;
  /** Tells `listener` of every change of state. Returns what stops it. */
  subscribe: (listener: () => void) => () => void;
}

interface Held {
  household: Snapshot;
  today: Today;
}

/** Those of `tasks` completed on `day` or later and not open again. Skipped tasks are not done. */
function doneSince(day: string, tasks: FinishedTask[], household: Snapshot): FinishedTask[] {
  const start = startOfDay(day, household.timezone);
  return tasks.filter(
    (task) =>
      task.status === 'COMPLETED' &&
      Date.parse(task.finished_at) >= start &&
      !household.tasks.some((open) => sameTask(open, task)),
  );
}

export function startTodayStore(live: LiveStore): TodayStore {
  let held: Held | undefined;
  const listeners = new Set<() => void>();
  let newest = 0;
  let failures = 0;
  let retry: ReturnType<typeof setTimeout> | undefined;
  let midnight: ReturnType<typeof setTimeout> | undefined;

  /** For a change of the day or the finished tasks. A change of the household alone tells no listener. */
  function set(next: Held | undefined) {
    held = next;
    tell(listeners);
  }

  async function request(day: string, timezone: string) {
    const asked = ++newest;
    const since = new Date(startOfDay(day, timezone)).toISOString();
    let answer: FinishedTask[];
    try {
      answer = await getFinishedTasks(since);
    } catch {
      if (asked === newest) retry = setTimeout(request, retryWait(failures++), day, timezone);
      return;
    }
    if (asked !== newest || !held) return;
    const { household } = held;
    set({ household, today: { day, finished: doneSince(day, answer, household) } });
  }

  /** Asks at once, in place of any retry that is waiting. */
  function ask(day: string, timezone: string) {
    clearTimeout(retry);
    failures = 0;
    void request(day, timezone);
  }

  /** Reads the day off the clock and sets the timer for its end. `changed` if it is not the day held. */
  function readDay(household: Snapshot): { day: string; changed: boolean } {
    const { timezone } = household;
    const day = dayIn(Date.now(), timezone);
    clearTimeout(midnight);
    midnight = setTimeout(turnDay, startOfDay(nextDay(day), timezone) - Date.now());
    if (day === held?.today.day) return { day, changed: false };
    const finished = held?.today.finished;
    set({ household, today: { day, finished: finished && doneSince(day, finished, household) } });
    return { day, changed: true };
  }

  /** Moves on from the day held, if it is over, and asks for the new one's tasks. */
  function turnDay() {
    if (!held) return;
    const { household } = held;
    const { day, changed } = readDay(household);
    if (changed) ask(day, household.timezone);
  }

  const onVisibilityChange = () => {
    if (document.visibilityState === 'visible') turnDay();
  };

  function end() {
    newest++;
    clearTimeout(retry);
    clearTimeout(midnight);
    document.removeEventListener('visibilitychange', onVisibilityChange);
    stopHearingOfChanges();
    stopHearingOfAnnouncements();
    set(undefined);
  }

  const stopHearingOfChanges = live.subscribe(() => {
    const next = live.getState();
    if (next.status === 'signed-out') return end();
    if (next.status !== 'signed-in' || !next.household || !held) return;
    const { household } = next;
    const { day, finished } = held.today;
    held = { household, today: held.today };
    // A task that has opened is dropped for good, so that deleting it does not bring it back.
    if (!finished) return;
    const stillDone = doneSince(day, finished, household);
    if (stillDone.length < finished.length) set({ household, today: { day, finished: stillDone } });
  });

  const stopHearingOfAnnouncements = live.subscribeAnnouncements((announcement) => {
    if (announcement.name === 'snapshot') {
      const { day } = readDay(announcement.data);
      ask(day, announcement.data.timezone);
    } else if (held) {
      ask(held.today.day, held.household.timezone);
    }
  });

  document.addEventListener('visibilitychange', onVisibilityChange);

  return {
    getState: () => held?.today,
    subscribe(listener) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
  };
}
