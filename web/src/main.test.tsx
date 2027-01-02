import { screen } from '@testing-library/react';
import { act } from 'react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { startLiveStore, type LiveState, type LiveStore } from './live/store';
import { startTodayStore } from './live/today';

vi.mock('./live/store');
vi.mock('./live/today');

const signedOut: LiveState = { status: 'signed-out' };
const store: LiveStore = {
  getState: () => signedOut,
  subscribe: () => () => {},
  subscribeAnnouncements: () => () => {},
  signOut: async () => {},
};

/** Runs main.tsx afresh, as opening the page does. */
const openPage = () => act(() => import('./main'));

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  vi.mocked(startLiveStore).mockReturnValue(store);
  vi.mocked(startTodayStore).mockReturnValue({ getState: () => undefined, subscribe: () => () => {} });
  document.body.innerHTML = '<div id="root"></div>';
});

afterEach(() => {
  Reflect.deleteProperty(navigator, 'standalone');
  delete document.documentElement.dataset.homeScreen;
});

test.each([
  { openedFrom: 'the home screen of an iPhone', standalone: true, marked: true },
  { openedFrom: 'Safari on an iPhone', standalone: false, marked: false },
  { openedFrom: 'a browser that does not say', standalone: undefined, marked: false },
])('marks the page as on the home screen when opened from $openedFrom: $marked', async ({ standalone, marked }) => {
  Object.defineProperty(navigator, 'standalone', { value: standalone, configurable: true });

  await openPage();

  expect('homeScreen' in document.documentElement.dataset).toBe(marked);
});

test('starts one store for the app, though strict mode draws everything twice', async () => {
  await openPage();

  expect(startLiveStore).toHaveBeenCalledOnce();
  expect(startTodayStore).toHaveBeenCalledExactlyOnceWith(store);
  expect(screen.getByRole('button', { name: 'Sign in' })).toBeDefined();
});
