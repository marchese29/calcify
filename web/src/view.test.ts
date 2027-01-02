import { expect, test } from 'vitest';

import type { Me, Snapshot } from './api/types';
import type { LiveState } from './live/store';
import { viewOf, type View } from './view';

const teela: Me = { id: 'teela', name: 'Teela', admin: false };

const views: [string, LiveState, View][] = [
  ['starting', { status: 'starting', lost: false }, { page: 'opening', message: 'Loading…' }],
  [
    'starting with the connection lost',
    { status: 'starting', lost: true },
    { page: 'opening', message: 'No connection. Trying to reconnect…' },
  ],
  ['signed out', { status: 'signed-out' }, { page: 'signed-out' }],
  [
    'signed in',
    { status: 'signed-in', me: teela, household: undefined, lost: false },
    { page: 'app', memberName: 'Teela' },
  ],
  [
    'signed in with the connection lost',
    { status: 'signed-in', me: teela, household: undefined, lost: true },
    { page: 'app', memberName: 'Teela', notice: 'No connection. Trying to reconnect…' },
  ],
];

test.each(views)('shows the right page when %s', (_, state, view) => {
  expect(viewOf(state)).toEqual(view);
});

test("names the member as the household does, which may be newer than the sign-in's name", () => {
  const household: Snapshot = {
    members: [
      { id: 'dan', name: 'Dan' },
      { id: 'teela', name: 'Teela Brown' },
    ],
    lists: [],
    templates: [],
    tasks: [],
    timezone: 'America/Los_Angeles',
  };

  const view = viewOf({ status: 'signed-in', me: teela, household, lost: false });

  expect(view).toEqual({ page: 'app', memberName: 'Teela Brown' });
});

test("names the member as the sign-in did when the household doesn't have them", () => {
  const household: Snapshot = {
    members: [{ id: 'dan', name: 'Dan' }],
    lists: [],
    templates: [],
    tasks: [],
    timezone: 'America/Los_Angeles',
  };

  const view = viewOf({ status: 'signed-in', me: teela, household, lost: false });

  expect(view).toEqual({ page: 'app', memberName: 'Teela' });
});
