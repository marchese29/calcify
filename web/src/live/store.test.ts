import { renderHook } from '@testing-library/react';
import { act } from 'react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { getFinishedTasks, getMe, RequestError, SignedOutError } from '../api/calls';
import type { Me, Snapshot, Task, Template } from '../api/types';
import { startLiveStore, type LiveState, type LiveStore } from './store';
import { useLiveState } from './useLiveState';

const dan: Me = { id: 'dan', name: 'Dan', admin: true };
const teela: Me = { id: 'teela', name: 'Teela', admin: false };

function task(list_id: string, uid: string, summary = uid): Task {
  return {
    list_id,
    uid,
    summary,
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

function template(id: string, summary = id): Template {
  return {
    id,
    summary,
    description: null,
    priority: 0,
    categories: [],
    alarm: null,
    list_id: 'home',
    schedule: { kind: 'none' },
    due_rule: { kind: 'no_deadline' },
    assignee: { kind: 'nobody' },
    on_completed: [],
  };
}

const snapshot: Snapshot = {
  members: [{ id: 'dan', name: 'Dan' }],
  lists: [{ id: 'home', name: 'Home' }],
  templates: [template('bins')],
  tasks: [task('home', 'a')],
  timezone: 'America/Los_Angeles',
};

const later: Snapshot = { ...snapshot, tasks: [task('home', 'b')] };

/** An event stream the test feeds by hand. Aborting its request breaks it, as with `fetch`. */
class Stream {
  open = true;
  private controller!: ReadableStreamDefaultController<Uint8Array>;
  readonly response: Response;

  constructor(signal: AbortSignal) {
    this.response = new Response(
      new ReadableStream<Uint8Array>({
        start: (controller) => void (this.controller = controller),
        cancel: () => void (this.open = false),
      }),
    );
    signal.addEventListener('abort', () => this.break());
  }

  private write(text: string) {
    this.controller.enqueue(new TextEncoder().encode(text));
  }

  async send(name: string, data: unknown) {
    this.write(`event: ${name}\ndata: ${JSON.stringify(data)}\n\n`);
    await settle();
  }

  async keepAlive() {
    this.write(': keep-alive\n\n');
    await settle();
  }

  async end() {
    if (this.open) this.controller.close();
    this.open = false;
    await settle();
  }

  async break() {
    if (this.open) this.controller.error(new TypeError('network error'));
    this.open = false;
    await settle();
  }
}

interface Call {
  path: string;
  signal: AbortSignal | null | undefined;
  answer: (response: Response) => void;
  fail: (error: Error) => void;
}

let calls: Call[];
let streams: Stream[];
let overlaps: number;

const fetchStandIn = vi.fn<typeof fetch>(
  (input, init) =>
    new Promise((answer, fail) => {
      if (input === '/api/events' && streams.some((stream) => stream.open)) overlaps++;
      calls.push({ path: input as string, signal: init?.signal, answer, fail });
      init?.signal?.addEventListener('abort', () => fail(new DOMException('aborted', 'AbortError')));
    }),
);

const settle = () => vi.advanceTimersByTimeAsync(0);
const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);
const paths = () => calls.map((call) => call.path);
const lastCall = () => calls[calls.length - 1];

async function answer(path: string, response: Response) {
  expect(lastCall().path).toBe(path);
  lastCall().answer(response);
  await settle();
}

const answerMe = (me: Me = dan) => answer('/api/me', Response.json(me));

async function answerStream(): Promise<Stream> {
  const stream = new Stream(lastCall().signal!);
  streams.push(stream);
  await answer('/api/events', stream.response);
  return stream;
}

async function connect(me: Me = dan, data: Snapshot = snapshot): Promise<Stream> {
  await answerMe(me);
  const stream = await answerStream();
  await stream.send('snapshot', data);
  return stream;
}

const status = (code: number) => new Response(null, { status: code });

function start() {
  const store = startLiveStore();
  const states: LiveState[] = [];
  store.subscribe(() => states.push(store.getState()));
  return { store, states };
}

async function connected() {
  const started = start();
  const stream = await connect();
  return { ...started, stream };
}

const signedIn = (household: Snapshot | undefined, lost = false, me = dan) => ({
  status: 'signed-in',
  me,
  household,
  lost,
});

function lost(store: LiveStore): boolean {
  const state = store.getState();
  return state.status !== 'signed-out' && state.lost;
}

/** Nothing is asked until `ms` have passed, and then `/api/me` is. */
async function expectRetryAfter(ms: number) {
  const asked = calls.length;
  await pass(ms - 1);
  expect(calls).toHaveLength(asked);
  await pass(1);
  expect(paths().slice(asked)).toEqual(['/api/me']);
}

async function becomeVisible() {
  document.dispatchEvent(new Event('visibilitychange'));
  await settle();
}

beforeEach(() => {
  calls = [];
  streams = [];
  overlaps = 0;
  vi.useFakeTimers();
  vi.stubGlobal('fetch', fetchStandIn);
});

afterEach(async () => {
  expect(overlaps, 'streams opened while one was open').toBe(0);
  // A 401 ends every store, so that none outlives its test.
  fetchStandIn.mockResolvedValueOnce(status(401));
  await expect(getMe(new AbortController().signal)).rejects.toThrow(SignedOutError);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test('starts as starting, then holds who is signed in and the whole snapshot', async () => {
  const { store } = start();
  expect(store.getState()).toEqual({ status: 'starting', lost: false });

  await answerMe();
  expect(store.getState()).toEqual(signedIn(undefined));
  const stream = await answerStream();
  await stream.send('snapshot', snapshot);

  expect(store.getState()).toEqual(signedIn(snapshot));
});

test.each([
  ['task', 'tasks', task('home', 'a', 'changed'), task('home', 'c')],
  ['template', 'templates', template('bins', 'changed'), template('cat')],
  ['list', 'lists', { id: 'home', name: 'changed' }, { id: 'yard', name: 'Yard' }],
  ['member', 'members', { id: 'dan', name: 'changed' }, { id: 'teela', name: 'Teela' }],
] as const)('adds, replaces and removes one whole %s', async (kind, field, changed, added) => {
  const { store, stream } = await connected();

  await stream.send(`${kind}.upserted`, changed);
  expect(store.getState()).toEqual(signedIn({ ...snapshot, [field]: [changed] }));
  await stream.send(`${kind}.upserted`, added);
  expect(store.getState()).toEqual(signedIn({ ...snapshot, [field]: [changed, added] }));
  await stream.send(`${kind}.removed`, changed);
  expect(store.getState()).toEqual(signedIn({ ...snapshot, [field]: [added] }));
});

test('knows a task by its list and uid together', async () => {
  const { store, stream } = await connected();
  const other = task('yard', 'a');

  await stream.send('task.upserted', other);
  expect(store.getState()).toEqual(signedIn({ ...snapshot, tasks: [...snapshot.tasks, other] }));
  await stream.send('task.removed', { list_id: 'home', uid: 'a', reason: 'completed' });

  expect(store.getState()).toEqual(signedIn({ ...snapshot, tasks: [other] }));
});

test('replaces everything with a second snapshot', async () => {
  const { store, stream } = await connected();
  const empty: Snapshot = { members: [], lists: [], templates: [], tasks: [], timezone: 'UTC' };

  await stream.send('snapshot', empty);

  expect(store.getState()).toEqual(signedIn(empty));
});

test.each([
  ['breaks', (stream: Stream) => stream.break()],
  ['carries data that is not JSON', (stream: Stream) => stream.send('task.upserted', undefined)],
])('is lost at once when the stream %s, and retries after 1, 2, 5 and 5 seconds', async (_, drop) => {
  const { store, stream } = await connected();

  await drop(stream);
  expect(store.getState()).toEqual(signedIn(snapshot, true));
  for (const wait of [1000, 2000, 5000, 5000]) {
    await expectRetryAfter(wait);
    expect(store.getState()).toEqual(signedIn(snapshot, true));
    await answer('/api/me', status(503));
  }
  await pass(5000);
  await connect(dan, later);

  expect(store.getState()).toEqual(signedIn(later));
});

test('starts the count of retries again at a snapshot', async () => {
  const { stream } = await connected();
  await stream.break();
  await pass(1000);
  await answer('/api/me', status(503));
  await pass(2000);

  await (await connect()).break();

  await expectRetryAfter(1000);
});

test('tries again at once after a clean end, and is never lost', async () => {
  const { store, states, stream } = await connected();

  await stream.end();
  expect(paths().slice(2)).toEqual(['/api/me']);
  await connect(dan, later);

  expect(store.getState()).toEqual(signedIn(later));
  expect(states.filter((state) => state.status !== 'signed-out' && state.lost)).toEqual([]);
});

test.each([
  ['/api/me answers 503', () => answer('/api/me', status(503))],
  ['the stream answers 503', async () => answerMe().then(() => answer('/api/events', status(503)))],
  [
    '/api/me cannot be sent',
    async () => {
      lastCall().fail(new TypeError('Failed to fetch'));
      await settle();
    },
  ],
])('is lost when the attempt after a clean end fails because %s', async (_, fail) => {
  const { store, stream } = await connected();
  await stream.end();
  expect(lost(store)).toBe(false);

  await fail();

  expect(store.getState()).toEqual(signedIn(snapshot, true));
  await expectRetryAfter(1000);
  await answer('/api/me', status(503));
  await expectRetryAfter(2000);
});

test('is lost when a stream ends cleanly before its snapshot', async () => {
  const { store } = start();
  await answerMe();

  await (await answerStream()).end();

  expect(store.getState()).toEqual(signedIn(undefined, true));
  await expectRetryAfter(1000);
  await answerMe();
  expect(lost(store)).toBe(true);
  await (await answerStream()).end();
  await expectRetryAfter(2000);
});

test('is lost when a stream opened at once ends cleanly within 5 seconds', async () => {
  const { store, stream } = await connected();
  await stream.end();
  const again = await connect();
  await pass(4999);

  await again.end();

  expect(lost(store)).toBe(true);
  await expectRetryAfter(1000);
});

test('tries again at once when a stream opened at once ends cleanly after 5 seconds', async () => {
  // The 5 seconds are a timer's, as the browser tests hold the clock still.
  vi.spyOn(Date, 'now').mockReturnValue(0);
  const { store, stream } = await connected();
  await stream.end();
  const again = await connect();
  await pass(5000);

  await again.end();

  expect(lost(store)).toBe(false);
  expect(lastCall().path).toBe('/api/me');
  expect(calls).toHaveLength(5);
});

test('tries again at once when a stream opened by a retry ends cleanly within 5 seconds', async () => {
  const { store, stream } = await connected();
  await stream.break();
  await pass(1000);

  await (await connect()).end();

  expect(lost(store)).toBe(false);
  expect(calls).toHaveLength(5);
});

async function expectNothingMore(store: LiveStore) {
  expect(store.getState()).toEqual({ status: 'signed-out' });
  const asked = calls.length;
  await pass(10 * 60_000);
  await becomeVisible();
  expect(calls).toHaveLength(asked);
}

test.each([
  ['/api/me', () => answer('/api/me', status(401))],
  ['the stream', async () => answerMe().then(() => answer('/api/events', status(401)))],
])('signs out without being lost when the session ends and %s says 401', async (_, refuse) => {
  const { store, states, stream } = await connected();

  await stream.end();
  await refuse();

  await expectNothingMore(store);
  expect(states.filter((state) => state.status !== 'signed-out' && state.lost)).toEqual([]);
});

test('signs out on a 401 at the first /api/me', async () => {
  const { store } = start();

  await answer('/api/me', status(401));

  await expectNothingMore(store);
});

async function otherCallSays401() {
  fetchStandIn.mockResolvedValueOnce(status(401));
  await expect(getFinishedTasks('2027-01-12T00:00:00-08:00')).rejects.toThrow(SignedOutError);
}

test('signs out on a 401 from another call, and aborts the stream', async () => {
  const { store, stream } = await connected();

  await otherCallSays401();

  expect(stream.open).toBe(false);
  await expectNothingMore(store);
});

test('ignores an answer still on its way when it signs out', async () => {
  const { store } = start();
  lastCall().answer(Response.json(dan));

  await otherCallSays401();
  await settle();

  await expectNothingMore(store);
});

test('asks no more when a 401 comes while it waits to retry', async () => {
  const { store, stream } = await connected();
  await stream.break();

  await otherCallSays401();

  await expectNothingMore(store);
});

test('stays starting when the first /api/me fails, and tries again', async () => {
  const { store } = start();

  await answer('/api/me', status(503));

  expect(store.getState()).toEqual({ status: 'starting', lost: true });
  await expectRetryAfter(1000);
  await connect();
  expect(store.getState()).toEqual(signedIn(snapshot));
});

test.each([
  ['a clean end', (stream: Stream) => stream.end()],
  ['a break', async (stream: Stream) => stream.break().then(() => pass(1000))],
])('names the member the newest /api/me gave, after %s', async (_, drop) => {
  const { store, states } = start();
  await drop(await connect(teela));
  const before = states.length;

  await answerMe(dan);
  expect(store.getState()).toMatchObject({ me: dan, household: snapshot });
  await (await answerStream()).send('snapshot', later);

  expect(store.getState()).toEqual(signedIn(later));
  expect(states.slice(before).map((state) => state.status === 'signed-in' && state.me)).toEqual([dan, dan]);
});

test.each([
  ['/api/me', async () => {}],
  ['the stream', () => answerMe()],
  [
    'the stream with its snapshot',
    async () => {
      await connect();
    },
  ],
])('aborts %s after 60 silent seconds, and connects again', async (_, reach) => {
  const { store } = start();
  await reach();
  const { signal } = lastCall();

  await pass(59_999);
  expect(signal!.aborted).toBe(false);
  expect(lost(store)).toBe(false);
  await pass(1);

  expect(signal!.aborted).toBe(true);
  expect(lost(store)).toBe(true);
  await expectRetryAfter(1000);
});

test('counts the 60 seconds by a timer while Date.now() stands still', async () => {
  vi.spyOn(Date, 'now').mockReturnValue(0);
  const { store } = await connected();

  await pass(60_000);

  expect(lost(store)).toBe(true);
});

test('stays connected on keep-alives alone', async () => {
  const { store, stream } = await connected();

  for (let beat = 0; beat < 15; beat++) {
    await pass(20_000);
    await stream.keepAlive();
  }

  expect(store.getState()).toEqual(signedIn(snapshot));
  expect(calls).toHaveLength(2);
});

test('ends a silent stream at once when the page becomes visible past the limit', async () => {
  const { store, stream } = await connected();
  vi.setSystemTime(Date.now() + 60_000);

  await becomeVisible();

  expect(stream.open).toBe(false);
  expect(lost(store)).toBe(true);
});

test('does not check the limit when the page is hidden', async () => {
  const { stream } = await connected();
  vi.setSystemTime(Date.now() + 60_000);
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');

  await becomeVisible();

  expect(stream.open).toBe(true);
});

test('retries at once when the page becomes visible while waiting', async () => {
  const { stream } = await connected();
  await stream.break();

  await becomeVisible();

  expect(paths().slice(2)).toEqual(['/api/me']);
});

test('does nothing when the page becomes visible on a healthy stream', async () => {
  const { store, stream } = await connected();
  vi.setSystemTime(Date.now() + 59_000);

  await becomeVisible();

  expect(stream.open).toBe(true);
  expect(store.getState()).toEqual(signedIn(snapshot));
  expect(calls).toHaveLength(2);
});

test('announces each snapshot and removed task, once the state holds it', async () => {
  const { store } = start();
  const heard: unknown[] = [];
  const stop = store.subscribeAnnouncements((announcement) => {
    const state = store.getState();
    heard.push([announcement, state.status === 'signed-in' && state.household?.tasks]);
  });
  const removed = { list_id: 'home', uid: 'a', reason: 'skipped' };

  const stream = await connect();
  await stream.send('task.upserted', task('home', 'c'));
  await stream.send('task.removed', removed);
  await stream.end();
  const again = await connect(dan, later);

  expect(heard).toEqual([
    [{ name: 'snapshot', data: snapshot }, snapshot.tasks],
    [{ name: 'task.removed', data: removed }, [task('home', 'c')]],
    [{ name: 'snapshot', data: later }, later.tasks],
  ]);
  stop();
  await again.send('snapshot', snapshot);
  expect(heard).toHaveLength(3);
});

test('keeps its stream when a listener throws', async () => {
  const reported: unknown[] = [];
  const onError = (event: ErrorEvent) => {
    reported.push(event.error);
    event.preventDefault();
  };
  window.addEventListener('error', onError);
  const store = startLiveStore();
  const fromState = new Error('state listener');
  const fromAnnouncement = new Error('announcement listener');
  const heard: unknown[] = [];
  store.subscribe(() => {
    throw fromState;
  });
  store.subscribeAnnouncements(() => {
    throw fromAnnouncement;
  });
  store.subscribeAnnouncements((announcement) => heard.push(announcement));

  await connect();

  expect(store.getState()).toEqual(signedIn(snapshot));
  expect(heard).toEqual([{ name: 'snapshot', data: snapshot }]);
  expect(reported).toContain(fromState);
  expect(reported).toContain(fromAnnouncement);
  await pass(10_000);
  expect(paths()).toEqual(['/api/me', '/api/events']);
  expect(lastCall().signal!.aborted).toBe(false);
  // Nor does it replace a 401's error, and signing out here keeps its last throw within this test.
  await otherCallSays401();
  window.removeEventListener('error', onError);
});

test.each([204, 401])('signs out when /auth/logout answers %i, and aborts the stream', async (code) => {
  const { store, states, stream } = await connected();
  const before = states.length;

  const signingOut = store.signOut();
  await answer('/auth/logout', status(code));
  await signingOut;

  expect(stream.open).toBe(false);
  expect(states.slice(before)).toEqual([{ status: 'signed-out' }]);
  await expectNothingMore(store);
});

test('stays signed in with its stream when signing out fails', async () => {
  const { store, stream } = await connected();

  const signingOut = expect(store.signOut()).rejects.toThrow(RequestError);
  await answer('/auth/logout', status(503));
  await signingOut;

  expect(stream.open).toBe(true);
  expect(store.getState()).toEqual(signedIn(snapshot));
});

test('gives React the state as it changes', async () => {
  const { store } = start();
  const { result } = renderHook(() => useLiveState(store));
  expect(result.current).toEqual({ status: 'starting', lost: false });

  await act(async () => void (await connect()));

  expect(result.current).toEqual(signedIn(snapshot));
});
