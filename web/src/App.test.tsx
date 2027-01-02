import { act, render, screen } from '@testing-library/react';
import { expect, test } from 'vitest';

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

test('shows the app with a session', () => {
  render(<App store={storeIn(signedIn)} />);

  expect(screen.getByRole('heading', { name: 'Calcify' })).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Sign in' })).toBeNull();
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
});
