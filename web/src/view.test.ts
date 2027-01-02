import { expect, test } from 'vitest';

import type { Me } from './api/types';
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
  ['signed in', { status: 'signed-in', me: teela, household: undefined, lost: false }, { page: 'app' }],
  [
    'signed in with the connection lost',
    { status: 'signed-in', me: teela, household: undefined, lost: true },
    { page: 'app', notice: 'No connection. Trying to reconnect…' },
  ],
];

test.each(views)('shows the right page when %s', (_, state, view) => {
  expect(viewOf(state)).toEqual(view);
});
