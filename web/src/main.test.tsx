import { screen } from '@testing-library/react';
import { act } from 'react';
import { expect, test, vi } from 'vitest';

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

test('starts one store for the app, though strict mode draws everything twice', async () => {
  vi.mocked(startLiveStore).mockReturnValue(store);
  vi.mocked(startTodayStore).mockReturnValue({ getState: () => undefined, subscribe: () => () => {} });
  document.body.innerHTML = '<div id="root"></div>';

  await act(() => import('./main'));

  expect(startLiveStore).toHaveBeenCalledOnce();
  expect(startTodayStore).toHaveBeenCalledExactlyOnceWith(store);
  expect(screen.getByRole('button', { name: 'Sign in' })).toBeDefined();
});
