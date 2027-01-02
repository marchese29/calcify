import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';

import { App } from './App';
import type { Me, Task } from './api/types';
import type { LiveState, LiveStore } from './live/store';
import type { Today, TodayStore } from './live/today';

const teela: Me = { id: 'teela', name: 'Teela', admin: false };
const signedIn: LiveState = { status: 'signed-in', me: teela, household: undefined, lost: false };

/** A store that stays in one state. */
function storeIn(state: LiveState): LiveStore {
  return {
    getState: () => state,
    subscribe: () => () => {},
    subscribeAnnouncements: () => () => {},
    signOut: async () => {},
  };
}

/** A store of the day that has none yet, as before the first snapshot. */
const noToday: TodayStore = { getState: () => undefined, subscribe: () => () => {} };

// Every test starts at '/', whatever address the one before it left.
afterEach(() => {
  window.history.replaceState(null, '', '/');
});

test('says it is loading, with nothing to sign in with, until it is known who is signed in', () => {
  render(<App store={storeIn({ status: 'starting', lost: false })} todayStore={noToday} />);

  expect(screen.getByText('Loading…')).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Sign in' })).toBeNull();
});

test('says the connection is lost, with nothing to sign in with, while it cannot ask who is signed in', () => {
  render(<App store={storeIn({ status: 'starting', lost: true })} todayStore={noToday} />);

  expect(screen.getByText('No connection. Trying to reconnect…')).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Sign in' })).toBeNull();
});

test('announces to a screen reader that the connection was lost while it was loading', () => {
  let state: LiveState = { status: 'starting', lost: false };
  let changed = () => {};
  const store: LiveStore = {
    ...storeIn(state),
    getState: () => state,
    subscribe(listener) {
      changed = listener;
      return () => {};
    },
  };
  render(<App store={store} todayStore={noToday} />);
  // A screen reader announces a change inside a status it already knows, so it has to be the same one afterwards.
  const status = screen.getByRole('status');

  act(() => {
    state = { status: 'starting', lost: true };
    changed();
  });

  expect(status.textContent).toBe('No connection. Trying to reconnect…');
});

test('shows the signed-out page without a session', () => {
  render(<App store={storeIn({ status: 'signed-out' })} todayStore={noToday} />);

  expect(screen.getByRole('heading', { name: 'Calcify' })).toBeDefined();
  expect(screen.getByRole('button', { name: 'Sign in' })).toBeDefined();
});

test('shows the app with a session, before the first snapshot', () => {
  render(<App store={storeIn(signedIn)} todayStore={noToday} />);

  expect(screen.getByRole('navigation', { name: 'Main' })).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Sign in' })).toBeNull();
});

test('follows the store of the day on the Dashboard', () => {
  const household = { members: [], lists: [], templates: [], tasks: [], timezone: 'America/Los_Angeles' };
  let today: Today = { day: '2027-01-12', finished: undefined };
  let changed = () => {};
  const todayStore: TodayStore = {
    getState: () => today,
    subscribe(listener) {
      changed = listener;
      return () => {};
    },
  };
  render(<App store={storeIn({ ...signedIn, household })} todayStore={todayStore} />);
  expect(screen.getByRole('main').textContent).toBe('Loading…');

  act(() => {
    today = { day: '2027-01-12', finished: [] };
    changed();
  });

  expect(screen.getByRole('main').textContent).toBe('Nothing to do.');
});

test("moves groups and due labels when the household's day changes", () => {
  const dishes: Task = {
    list_id: 'house',
    uid: 'dishes',
    etag: '1',
    summary: 'Do the dishes',
    description: null,
    due: '2027-01-13',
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
  const household = { members: [], lists: [], templates: [], tasks: [dishes], timezone: 'America/Los_Angeles' };
  let today: Today = { day: '2027-01-12', finished: [] };
  let changed = () => {};
  const todayStore: TodayStore = {
    getState: () => today,
    subscribe(listener) {
      changed = listener;
      return () => {};
    },
  };
  render(<App store={storeIn({ ...signedIn, household })} todayStore={todayStore} />);
  expect(screen.getByRole('heading', { name: 'Coming up · 1' })).toBeDefined();
  expect(screen.getByText('Tomorrow')).toBeDefined();

  act(() => {
    today = { day: '2027-01-13', finished: [] };
    changed();
  });

  expect(screen.getByRole('heading', { name: 'Today · 1' })).toBeDefined();
  expect(screen.queryByRole('heading', { name: 'Coming up · 1' })).toBeNull();
  expect(screen.queryByText('Tomorrow')).toBeNull();
});

test('keeps the app, and says that the connection is lost, while it is', () => {
  let state: LiveState = signedIn;
  let changed = () => {};
  const store: LiveStore = {
    ...storeIn(signedIn),
    getState: () => state,
    subscribe(listener) {
      changed = listener;
      return () => {};
    },
  };
  render(<App store={store} todayStore={noToday} />);
  const nav = screen.getByRole('navigation', { name: 'Main' });

  act(() => {
    state = { ...signedIn, lost: true };
    changed();
  });

  expect(screen.getByRole('navigation', { name: 'Main' })).toBe(nav);
  expect(screen.getByRole('status').textContent).toBe('No connection. Trying to reconnect…');
});

test("shows the screen of the browser's address with a session", () => {
  window.history.replaceState(null, '', '/admin');

  render(<App store={storeIn(signedIn)} todayStore={noToday} />);

  expect(screen.getByRole('heading', { name: 'Admin' })).toBeDefined();
});

test('names the member on Admin, and signs out through the store', () => {
  window.history.replaceState(null, '', '/admin');
  const signOut = vi.fn(() => new Promise<void>(() => {}));
  render(<App store={{ ...storeIn(signedIn), signOut }} todayStore={noToday} />);

  fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));

  expect(screen.getByText('Signed in as Teela')).toBeDefined();
  expect(signOut).toHaveBeenCalledOnce();
});

test('leaves an address as it is, with no nav, without a session', () => {
  window.history.replaceState(null, '', '/nowhere');

  render(<App store={storeIn({ status: 'signed-out' })} todayStore={noToday} />);

  expect(screen.queryByRole('navigation')).toBeNull();
  expect(window.location.pathname).toBe('/nowhere');
});

test('changes to the signed-out page when the session ends', () => {
  let state: LiveState = signedIn;
  let changed = () => {};
  const store: LiveStore = {
    ...storeIn(signedIn),
    getState: () => state,
    subscribe(listener) {
      changed = listener;
      return () => {};
    },
  };
  render(<App store={store} todayStore={noToday} />);

  act(() => {
    state = { status: 'signed-out' };
    changed();
  });

  expect(screen.getByRole('button', { name: 'Sign in' })).toBeDefined();
  expect(screen.queryByRole('navigation')).toBeNull();
});
