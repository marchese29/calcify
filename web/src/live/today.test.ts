import { renderHook } from '@testing-library/react';
import { act } from 'react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import type { FinishedTask, Snapshot, Task, TaskRemoved } from '../api/types';
import type { Announcement, LiveState, LiveStore } from './store';
import { startTodayStore, type TodayStore } from './today';
import { useToday } from './useToday';

function task(uid: string): Task {
  return {
    list_id: 'home',
    uid,
    summary: uid,
    etag: '1',
    description: null,
    due: null,
    start: null,
    status: 'NEEDS-ACTION',
    completed: null,
    priority: 0,
    categories: [],
    alarm: null,
    template_id: null,
    prev_uid: null,
    assignee: null,
    state: null,
    blocked_reason: null,
    one_time: false,
  };
}

const done = (uid: string, finished_at = '2027-01-12T09:00:00-08:00'): FinishedTask => ({
  ...task(uid),
  status: 'COMPLETED',
  completed: finished_at,
  finished_at,
});

const household = (...tasks: Task[]): Snapshot => ({
  members: [],
  lists: [],
  templates: [],
  tasks,
  timezone: 'America/Los_Angeles',
});

const NOON = Date.parse('2027-01-12T12:00:00-08:00');
const TODAY_START = '2027-01-12T08:00:00.000Z';
const TOMORROW_START = '2027-01-13T08:00:00.000Z';
const HOUR = 60 * 60 * 1000;

/** A live store the test moves by hand, telling of things in the order the real one does. */
class Live {
  state: LiveState = { status: 'starting', lost: false };
  listeners = new Set<() => void>();
  announcementListeners = new Set<(announcement: Announcement) => void>();
  readonly store: LiveStore = {
    getState: () => this.state,
    subscribe: (listener) => {
      this.listeners.add(listener);
      return () => void this.listeners.delete(listener);
    },
    subscribeAnnouncements: (listener) => {
      this.announcementListeners.add(listener);
      return () => void this.announcementListeners.delete(listener);
    },
    signOut: async () => {},
  };

  private set(state: LiveState) {
    this.state = state;
    for (const listener of this.listeners) listener();
  }

  private announce(announcement: Announcement) {
    for (const listener of this.announcementListeners) listener(announcement);
  }

  /** The state with `data` as the household, as after any event. */
  hold(data: Snapshot | undefined) {
    this.set({ status: 'signed-in', me: { id: 'dan', name: 'Dan', admin: true }, household: data, lost: false });
  }

  snapshot(data = household()) {
    this.hold(data);
    this.announce({ name: 'snapshot', data });
  }

  removed(uid: string, reason: TaskRemoved['reason'] = 'completed', data = household()) {
    this.hold(data);
    this.announce({ name: 'task.removed', data: { list_id: 'home', uid, reason } });
  }

  signOut() {
    this.set({ status: 'signed-out' });
  }
}

interface Call {
  since: string | null;
  answer: (response: Response) => void;
  fail: (error: Error) => void;
}

let calls: Call[];
let live: Live;
let today: TodayStore;

const fetchStandIn = vi.fn<typeof fetch>(
  (input) =>
    new Promise((answer, fail) => {
      const url = new URL(input as string, 'http://calcify');
      expect(url.pathname).toBe('/api/tasks/finished');
      calls.push({ since: url.searchParams.get('since'), answer, fail });
    }),
);

const settle = () => vi.advanceTimersByTimeAsync(0);
const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);
const held = () => today.getState()?.finished?.map((each) => each.uid);

async function answer(tasks: FinishedTask[], call = calls.length - 1) {
  calls[call].answer(Response.json(tasks));
  await settle();
}

async function fail(call = calls.length - 1) {
  calls[call].fail(new TypeError('network error'));
  await settle();
}

async function becomeVisible() {
  document.dispatchEvent(new Event('visibilitychange'));
  await settle();
}

/** A store that has had its first snapshot and an answer with `tasks`. */
async function holding(...tasks: FinishedTask[]) {
  live.snapshot();
  await answer(tasks);
}

/** Nothing is asked until `ms` have passed, and then it is, once. */
async function expectRetryAfter(ms: number) {
  const asked = calls.length;
  await pass(ms - 1);
  expect(calls).toHaveLength(asked);
  await pass(1);
  expect(calls).toHaveLength(asked + 1);
}

beforeEach(() => {
  calls = [];
  vi.useFakeTimers();
  vi.setSystemTime(NOON);
  vi.stubGlobal('fetch', fetchStandIn);
  live = new Live();
  today = startTodayStore(live.store);
});

afterEach(() => {
  live.signOut();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.useRealTimers();
});

test('asks nothing and holds nothing before the first snapshot', async () => {
  live.hold(undefined);
  await becomeVisible();
  await pass(48 * HOUR);

  expect(calls).toHaveLength(0);
  expect(today.getState()).toBeUndefined();
});

test('holds the day at once, and the finished tasks from the first answer', async () => {
  live.snapshot();
  expect(today.getState()).toEqual({ day: '2027-01-12', finished: undefined });
  expect(calls.map((call) => call.since)).toEqual([TODAY_START]);

  await answer([done('a')]);

  expect(today.getState()).toEqual({ day: '2027-01-12', finished: [done('a')] });
});

test("holds the household's day, not the browser's", () => {
  vi.stubEnv('TZ', 'Asia/Tokyo');

  live.snapshot();

  expect(new Date().getDate()).toBe(13);
  expect(today.getState()?.day).toBe('2027-01-12');
});

test('asks once for every snapshot', () => {
  live.snapshot();
  live.snapshot();

  expect(calls).toHaveLength(2);
});

test.each(['completed', 'skipped', 'deleted'] as const)('asks once for a task removed as %s', (reason) => {
  live.snapshot();

  live.removed('a', reason);

  expect(calls).toHaveLength(2);
});

test('learns of a task finished while the stream was down from the next snapshot', async () => {
  live.snapshot(household(task('a')));
  await answer([]);

  live.snapshot(household());
  await answer([done('a')]);

  expect(held()).toEqual(['a']);
});

test("leaves out skipped tasks and those finished before the day's start", async () => {
  await holding(
    { ...done('skipped'), status: 'CANCELLED' },
    done('yesterday', '2027-01-11T23:59:59-08:00'),
    done('midnight', '2027-01-12T00:00:00-08:00'),
  );

  expect(held()).toEqual(['midnight']);
});

test.each([
  ['its answer comes', async () => answer([done('new', '2027-01-13T00:00:00-08:00')]), ['new']],
  ['the request fails', async () => fail(), []],
])("drops yesterday's tasks at midnight, before and after %s", async (_, settleRequest, after) => {
  await holding(done('a'));

  await pass(12 * HOUR - 1);
  expect(calls).toHaveLength(1);
  await pass(1);

  expect(today.getState()).toEqual({ day: '2027-01-13', finished: [] });
  expect(calls[1].since).toBe(TOMORROW_START);
  await settleRequest();
  expect(held()).toEqual(after);
});

test('moves on again at the next midnight', async () => {
  await holding();
  await pass(12 * HOUR);
  await answer([]);

  await pass(24 * HOUR);

  expect(today.getState()?.day).toBe('2027-01-14');
});

test.each([
  ['the page becomes visible', becomeVisible],
  ['a snapshot comes', async () => live.snapshot()],
])('moves the day on when %s after midnight and the timer was held back', async (_, happen) => {
  await holding(done('a'));
  // The clock moves and no timer runs.
  vi.setSystemTime(NOON + 13 * HOUR);

  await happen();

  expect(today.getState()).toEqual({ day: '2027-01-13', finished: [] });
  expect(calls.slice(1).map((call) => call.since)).toEqual([TOMORROW_START]);
});

test('asks nothing when the page becomes visible on the same day, or is hidden', async () => {
  await holding(done('a'));

  await becomeVisible();
  vi.setSystemTime(NOON + 13 * HOUR);
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
  await becomeVisible();

  expect(calls).toHaveLength(1);
  expect(today.getState()?.day).toBe('2027-01-12');
});

test('does not loop at midnight while the clock stands still', async () => {
  vi.spyOn(Date, 'now').mockReturnValue(NOON);
  await holding(done('a'));
  const timers = vi.spyOn(globalThis, 'setTimeout');

  await pass(48 * HOUR);

  expect(timers).toHaveBeenCalledTimes(4);
  expect(calls).toHaveLength(1);
  expect(today.getState()?.day).toBe('2027-01-12');
});

test('does not hold a task that was reopened before the answer came', async () => {
  live.snapshot();
  live.hold(household(task('a')));

  await answer([done('a'), done('b')]);

  expect(held()).toEqual(['b']);
});

test('drops a held task that is reopened, and does not bring it back when it is deleted', async () => {
  await holding(done('a'), done('b'));

  live.hold(household(task('a')));
  expect(held()).toEqual(['b']);
  live.removed('a', 'deleted');
  expect(held()).toEqual(['b']);
  await answer([done('b')]);

  expect(held()).toEqual(['b']);
});

test('holds a task that is reopened and completed again with its new time', async () => {
  await holding(done('a'));

  live.hold(household(task('a')));
  live.removed('a');
  await answer([done('a', '2027-01-12T11:00:00-08:00')]);

  expect(today.getState()?.finished).toEqual([done('a', '2027-01-12T11:00:00-08:00')]);
});

test.each([
  ['before', [1, 0]],
  ['after', [0, 1]],
])("takes only the newer request's answer, which arrives %s the older one's", async (_, order) => {
  live.snapshot();
  live.removed('a');
  const answers = [[done('old')], [done('new')]];

  for (const call of order) await answer(answers[call], call);

  expect(held()).toEqual(['new']);
});

test('does not retry an older request that fails', async () => {
  live.snapshot();
  live.removed('a');

  await fail(0);
  await pass(10_000);

  expect(calls).toHaveLength(2);
});

test('keeps what is held and asks again after 1, 2, 5 and 5 seconds', async () => {
  await holding(done('a'));
  live.removed('b');

  for (const wait of [1_000, 2_000, 5_000, 5_000]) {
    await fail();
    expect(held()).toEqual(['a']);
    await expectRetryAfter(wait);
  }
  await answer([done('a'), done('b')]);

  expect(held()).toEqual(['a', 'b']);
});

test.each([
  ['snapshot', () => live.snapshot()],
  ['removed task', () => live.removed('a')],
])('asks at once for a %s while waiting, and starts the waits again', async (_, happen) => {
  live.snapshot();
  await fail();
  await expectRetryAfter(1_000);
  await fail();

  happen();

  expect(calls).toHaveLength(3);
  await fail();
  await expectRetryAfter(1_000);
  await answer([]);
  await pass(10_000);
  expect(calls).toHaveLength(4);
});

test.each([
  ['a request is on its way', async () => {}],
  ['a retry is waiting', async () => fail()],
])('holds and asks nothing more after signing out while %s', async (_, prepare) => {
  await holding(done('a'));
  live.removed('b');
  await prepare();

  live.signOut();
  await answer([done('b')]);
  await becomeVisible();
  await pass(48 * HOUR);

  expect(today.getState()).toBeUndefined();
  expect(calls).toHaveLength(2);
  expect(vi.getTimerCount()).toBe(0);
  expect(live.listeners.size + live.announcementListeners.size).toBe(0);
});

test('asks and tells the others when a listener throws', () => {
  const reported: unknown[] = [];
  const onError = (event: ErrorEvent) => {
    reported.push(event.error);
    event.preventDefault();
  };
  window.addEventListener('error', onError);
  const thrown = new Error('listener');
  const heard: unknown[] = [];
  today.subscribe(() => {
    throw thrown;
  });
  today.subscribe(() => heard.push(today.getState()));

  live.snapshot();

  expect(calls).toHaveLength(1);
  expect(heard).toEqual([{ day: '2027-01-12', finished: undefined }]);
  expect(reported).toContain(thrown);
  // Signing out here keeps its last throw within this test.
  live.signOut();
  window.removeEventListener('error', onError);
});

test('is read by a hook, which follows it', async () => {
  const { result } = renderHook(() => useToday(today));
  expect(result.current).toBeUndefined();

  act(() => live.snapshot());
  await act(() => answer([done('a')]));

  expect(result.current).toEqual({ day: '2027-01-12', finished: [done('a')] });
});
