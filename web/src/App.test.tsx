import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';

import { App } from './App';
import type { Me } from './api/types';
import type { LiveState, LiveStore } from './live/store';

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

// Every test starts at '/', whatever address the one before it left.
afterEach(() => {
  window.history.replaceState(null, '', '/');
});

test('says it is loading, with nothing to sign in with, until it is known who is signed in', () => {
  render(<App store={storeIn({ status: 'starting', lost: false })} />);

  expect(screen.getByText('Loading…')).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Sign in' })).toBeNull();
});

test('says the connection is lost, with nothing to sign in with, while it cannot ask who is signed in', () => {
  render(<App store={storeIn({ status: 'starting', lost: true })} />);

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
  render(<App store={store} />);
  // A screen reader announces a change inside a status it already knows, so it has to be the same one afterwards.
  const status = screen.getByRole('status');

  act(() => {
    state = { status: 'starting', lost: true };
    changed();
  });

  expect(status.textContent).toBe('No connection. Trying to reconnect…');
});

test('shows the signed-out page without a session', () => {
  render(<App store={storeIn({ status: 'signed-out' })} />);

  expect(screen.getByRole('heading', { name: 'Calcify' })).toBeDefined();
  expect(screen.getByRole('button', { name: 'Sign in' })).toBeDefined();
});

test('shows the app with a session, before the first snapshot', () => {
  render(<App store={storeIn(signedIn)} />);

  expect(screen.getByRole('navigation', { name: 'Main' })).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Sign in' })).toBeNull();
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
  render(<App store={store} />);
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

  render(<App store={storeIn(signedIn)} />);

  expect(screen.getByRole('heading', { name: 'Admin' })).toBeDefined();
});

test('names the member on Admin, and signs out through the store', () => {
  window.history.replaceState(null, '', '/admin');
  const signOut = vi.fn(() => new Promise<void>(() => {}));
  render(<App store={{ ...storeIn(signedIn), signOut }} />);

  fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));

  expect(screen.getByText('Signed in as Teela')).toBeDefined();
  expect(signOut).toHaveBeenCalledOnce();
});

test('leaves an address as it is, with no nav, without a session', () => {
  window.history.replaceState(null, '', '/nowhere');

  render(<App store={storeIn({ status: 'signed-out' })} />);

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
  render(<App store={store} />);

  act(() => {
    state = { status: 'signed-out' };
    changed();
  });

  expect(screen.getByRole('button', { name: 'Sign in' })).toBeDefined();
  expect(screen.queryByRole('navigation')).toBeNull();
});
