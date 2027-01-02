import { beforeEach, expect, test, vi } from 'vitest';

import type { Me, Snapshot } from './api/types';
import { dashboardOf, type DashboardView } from './dashboardView';
import type { LiveState } from './live/store';
import type { Today } from './live/today';
import { viewOf, type View } from './view';

vi.mock('./dashboardView');

const teela: Me = { id: 'teela', name: 'Teela', admin: false };
const dashboard: DashboardView = { kind: 'empty', text: 'Nothing to do.' };

beforeEach(() => {
  vi.mocked(dashboardOf).mockReturnValue(dashboard);
});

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
    { page: 'app', memberName: 'Teela', dashboard },
  ],
  [
    'signed in with the connection lost',
    { status: 'signed-in', me: teela, household: undefined, lost: true },
    { page: 'app', memberName: 'Teela', dashboard, notice: 'No connection. Trying to reconnect…' },
  ],
];

test.each(views)('shows the right page when %s', (_, state, view) => {
  expect(viewOf(state, undefined, false, 'household')).toEqual(view);
});

test.each([
  ['cut', false, 'household'],
  ['opened', true, 'mine'],
] as const)('makes the Dashboard for the signed-in member, with Coming up %s, showing %s', (_, open, whose) => {
  const household: Snapshot = {
    members: [{ id: 'teela', name: 'Teela' }],
    lists: [],
    templates: [],
    tasks: [],
    timezone: 'America/Los_Angeles',
  };
  const today: Today = { day: '2027-01-12', finished: [] };

  viewOf({ status: 'signed-in', me: teela, household, lost: false }, today, open, whose);

  expect(dashboardOf).toHaveBeenCalledWith(household, today, 'teela', open, whose);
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

  const view = viewOf({ status: 'signed-in', me: teela, household, lost: false }, undefined, false, 'household');

  expect(view).toEqual({ page: 'app', memberName: 'Teela Brown', dashboard });
});

test("names the member as the sign-in did when the household doesn't have them", () => {
  const household: Snapshot = {
    members: [{ id: 'dan', name: 'Dan' }],
    lists: [],
    templates: [],
    tasks: [],
    timezone: 'America/Los_Angeles',
  };

  const view = viewOf({ status: 'signed-in', me: teela, household, lost: false }, undefined, false, 'household');

  expect(view).toEqual({ page: 'app', memberName: 'Teela', dashboard });
});
