// The household's live state: one attempt after another asks who is signed in and then reads the event stream.

import { getMe, logout, onSignedOut, openStream, SignedOutError } from '../api/calls';
import { readEvents, type ServerEvent } from '../api/events';
import type { Me, Snapshot } from '../api/types';
import { applyChange } from './household';

/** `lost` says that the connection is lost. `household` is absent until the first snapshot. */
export type LiveState =
  | { status: 'starting'; lost: boolean }
  | { status: 'signed-out' }
  | { status: 'signed-in'; me: Me; household: Snapshot | undefined; lost: boolean };

export type Announcement = Extract<ServerEvent, { name: 'snapshot' | 'task.removed' }>;

export interface LiveStore {
  getState: () => LiveState;
  /** Tells `listener` of every change of state. Returns what stops it. */
  subscribe: (listener: () => void) => () => void;
  /** Tells `listener` of each snapshot and removed task, once the state holds it. Returns what stops it. */
  subscribeAnnouncements: (listener: (announcement: Announcement) => void) => () => void;
  /** Rejects if the server could not be told, and the member stays signed in. */
  signOut: () => Promise<void>;
}

/** A request or stream with no bytes for this long is lost. */
const SILENCE_LIMIT_MS = 60_000;
/** A stream opened at once after a clean end, and ended cleanly this soon, is lost. */
const SHORT_STREAM_MS = 5_000;
/** The waits before the retries; the last one repeats. */
const RETRY_MS = [1_000, 2_000, 5_000];

export function startLiveStore(): LiveStore {
  let state: LiveState = { status: 'starting', lost: false };
  const listeners = new Set<() => void>();
  const announcementListeners = new Set<(announcement: Announcement) => void>();
  const ended = new AbortController();
  let failures = 0;
  // What the page becoming visible does now: timers may have been held back while it was hidden.
  let wake = () => {};

  /** Calls every listener. What one throws is reported as an uncaught error, and stops neither the others nor the stream. */
  function tell<Args extends unknown[]>(all: Set<(...args: Args) => void>, ...args: Args) {
    for (const listener of all) {
      try {
        listener(...args);
      } catch (error) {
        reportError(error);
      }
    }
  }

  function set(next: LiveState) {
    state = next;
    tell(listeners);
  }

  /** One `/api/me` and stream, until the stream ends. True if the next attempt is to start at once. */
  async function attempt(atOnce: boolean): Promise<boolean> {
    const silent = new AbortController();
    const signal = AbortSignal.any([ended.signal, silent.signal]);
    let deadline: number;
    let silenceTimer: ReturnType<typeof setTimeout> | undefined;
    let shortTimer: ReturnType<typeof setTimeout> | undefined;
    const heard = () => {
      clearTimeout(silenceTimer);
      deadline = Date.now() + SILENCE_LIMIT_MS;
      silenceTimer = setTimeout(() => silent.abort(), SILENCE_LIMIT_MS);
    };
    wake = () => {
      if (Date.now() >= deadline) silent.abort();
    };
    try {
      heard();
      const me = await getMe(signal);
      signal.throwIfAborted();
      set(
        state.status === 'signed-in'
          ? { ...state, me }
          : { status: 'signed-in', me, household: undefined, lost: state.status === 'starting' && state.lost },
      );

      heard();
      const response = await openStream(signal);
      heard();
      let short = atOnce;
      shortTimer = setTimeout(() => (short = false), SHORT_STREAM_MS);
      let household: Snapshot | undefined;
      for await (const event of readEvents(response, heard)) {
        signal.throwIfAborted();
        // A stream starts with its snapshot (design doc 7.1).
        household = event.name === 'snapshot' ? event.data : applyChange(household!, event);
        if (event.name === 'snapshot') failures = 0;
        set({ status: 'signed-in', me, household, lost: false });
        if (event.name === 'snapshot' || event.name === 'task.removed') {
          tell(announcementListeners, event);
        }
      }
      return household !== undefined && !short;
    } catch {
      // A 401 has already signed out; a request or a stream that fails in any other way is a lost connection.
      return false;
    } finally {
      clearTimeout(silenceTimer);
      clearTimeout(shortTimer);
    }
  }

  function pause(ms: number): Promise<void> {
    return new Promise((resolve) => {
      const done = () => {
        clearTimeout(timer);
        resolve();
      };
      const timer = setTimeout(done, ms);
      wake = done;
    });
  }

  async function run() {
    let atOnce = false;
    while (!ended.signal.aborted) {
      atOnce = await attempt(atOnce);
      if (state.status === 'signed-out') return;
      if (atOnce) continue;
      set({ ...state, lost: true });
      await pause(RETRY_MS[Math.min(failures++, RETRY_MS.length - 1)]);
    }
  }

  const onVisibilityChange = () => {
    if (document.visibilityState === 'visible') wake();
  };

  function end() {
    if (ended.signal.aborted) return;
    ended.abort();
    stopHearingOf401();
    document.removeEventListener('visibilitychange', onVisibilityChange);
    set({ status: 'signed-out' });
  }

  const stopHearingOf401 = onSignedOut(end);
  document.addEventListener('visibilitychange', onVisibilityChange);
  void run();

  return {
    getState: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    subscribeAnnouncements(listener) {
      announcementListeners.add(listener);
      return () => void announcementListeners.delete(listener);
    },
    async signOut() {
      try {
        await logout();
      } catch (error) {
        if (!(error instanceof SignedOutError)) throw error;
      }
      end();
    },
  };
}
