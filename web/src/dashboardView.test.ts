import { afterEach, describe, expect, test, vi } from 'vitest';

import type { FinishedTask, Member, Snapshot, Task } from './api/types';
import { dashboardOf, type Card, type DashboardView } from './dashboardView';
import type { Today } from './live/today';

afterEach(() => void vi.unstubAllEnvs());

function task(uid: string, fields: Partial<Task> = {}): Task {
  return {
    list_id: 'house',
    uid,
    summary: uid,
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
    ...fields,
  };
}

const MEMBERS: Member[] = [
  { id: 'dan', name: 'Dan' },
  { id: 'teela', name: 'Teela' },
];

const household = (tasks: Task[], members = MEMBERS): Snapshot => ({
  members,
  lists: [],
  templates: [],
  tasks,
  timezone: 'America/Los_Angeles',
});

const today: Today = { day: '2027-01-12', finished: [] };

/** The groups of a view that has to be one of groups. */
function groupsOf(view: DashboardView) {
  if (view.kind !== 'groups') throw new Error(`The view is ${view.kind}`);
  return view.groups;
}

const titlesOf = (view: DashboardView) => groupsOf(view).map((group) => group.cards.map((card) => card.title));

const cardsOf = (view: DashboardView): Card[] => groupsOf(view).flatMap((group) => group.cards);

describe('loading and empty', () => {
  test('is loading before there is a household', () => {
    expect(dashboardOf(undefined, today, 'dan')).toEqual({ kind: 'loading' });
  });

  test('is loading before there is a day', () => {
    expect(dashboardOf(household([task('dishes')]), undefined, 'dan')).toEqual({ kind: 'loading' });
  });

  test('is loading with nothing open while the finished tasks are unknown', () => {
    const view = dashboardOf(household([]), { day: '2027-01-12', finished: undefined }, 'dan');

    expect(view).toEqual({ kind: 'loading' });
  });

  test('is empty with nothing open and nothing finished', () => {
    expect(dashboardOf(household([]), today, 'dan')).toEqual({ kind: 'empty' });
  });

  test('is not empty, and has no group yet, with nothing open and something finished', () => {
    const finished: FinishedTask = {
      ...task('dishes', { status: 'COMPLETED', completed: '2027-01-12T09:00:00-08:00' }),
      finished_at: '2027-01-12T09:00:00-08:00',
    };

    const view = dashboardOf(household([]), { day: '2027-01-12', finished: [finished] }, 'dan');

    expect(view).toEqual({ kind: 'groups', groups: [] });
  });

  test('shows the open tasks without waiting for the finished ones', () => {
    const view = dashboardOf(household([task('dishes')]), { day: '2027-01-12', finished: undefined }, 'dan');

    expect(titlesOf(view)).toEqual([['dishes']]);
  });
});

describe('groups', () => {
  test('puts the tasks of all lists in their groups, top to bottom, each counted in its heading', () => {
    const tasks = [
      task('someday'),
      task('later', { due: '2027-01-14' }),
      task('now', { due: '2027-01-12' }),
      task('tomorrow', { due: '2027-01-13', list_id: 'garden' }),
      task('late', { due: '2027-01-11' }),
    ];

    const view = dashboardOf(household(tasks), today, 'dan');

    expect(groupsOf(view).map((group) => [group.name, group.heading, group.cards.map((card) => card.title)])).toEqual([
      ['Overdue', 'Overdue · 1', ['late']],
      ['Today', 'Today · 1', ['now']],
      ['Coming up', 'Coming up · 2', ['tomorrow', 'later']],
      ['No deadline', 'No deadline · 1', ['someday']],
    ]);
  });

  test('leaves out a group with nothing in it', () => {
    const view = dashboardOf(household([task('someday'), task('late', { due: '2027-01-11' })]), today, 'dan');

    expect(groupsOf(view).map((group) => group.name)).toEqual(['Overdue', 'No deadline']);
  });

  test.each([
    // 21:00 on the 12th in Los Angeles, and already the 13th in UTC and in Tokyo.
    ['late in the evening', '2027-01-13T05:00:00Z', 'Today'],
    // 00:30 on the 13th in Los Angeles.
    ['just after midnight', '2027-01-13T08:30:00Z', 'Coming up'],
    // 23:30 on the 11th in Los Angeles, and the 12th in UTC.
    ['just before midnight', '2027-01-12T07:30:00Z', 'Overdue'],
  ])("takes a time due %s as the household's day of it, not the browser's", (_, due, group) => {
    vi.stubEnv('TZ', 'Asia/Tokyo');

    const view = dashboardOf(household([task('dishes', { due })]), today, 'dan');

    expect(groupsOf(view).map((each) => each.name)).toEqual([group]);
  });

  test.each(['Pacific/Kiritimati', 'Pacific/Pago_Pago'])(
    'takes a date as the day it is, with the browser in %s',
    (browser) => {
      vi.stubEnv('TZ', browser);

      const view = dashboardOf(household([task('dishes', { due: '2027-01-12' })]), today, 'dan');

      expect(groupsOf(view).map((each) => each.name)).toEqual(['Today']);
    },
  );
});

describe('order', () => {
  test('goes by due day before anything else', () => {
    const tasks = [
      task('a', { due: '2027-01-11', assignee: 'dan' }),
      task('b', { due: '2027-01-10', assignee: 'teela' }),
    ];

    expect(titlesOf(dashboardOf(household(tasks), today, 'dan'))).toEqual([['b', 'a']]);
  });

  test.each([
    ['dan', ["dan's", "nobody's", "teela's"]],
    ['teela', ["teela's", "dan's", "nobody's"]],
  ])("puts %s's own tasks first among those of a day, ahead of the title", (me, titles) => {
    const tasks = [
      task("teela's", { due: '2027-01-12', assignee: 'teela' }),
      task("nobody's", { due: '2027-01-12' }),
      task("dan's", { due: '2027-01-12', assignee: 'dan' }),
    ];

    expect(titlesOf(dashboardOf(household(tasks), today, me))).toEqual([titles]);
  });

  test("puts a member's own tasks first among those with no deadline too", () => {
    const tasks = [task('a', { assignee: 'teela' }), task('b', { assignee: 'dan' })];

    expect(titlesOf(dashboardOf(household(tasks), today, 'dan'))).toEqual([['b', 'a']]);
  });

  test('goes by title, ignoring case, among tasks that are equal so far', () => {
    const tasks = [
      task('1', { summary: 'cherry' }),
      task('2', { summary: 'banana' }),
      task('3', { summary: 'Cherry pie' }),
      task('4', { summary: 'Apple' }),
    ];

    expect(titlesOf(dashboardOf(household(tasks), today, 'dan'))).toEqual([
      ['Apple', 'banana', 'cherry', 'Cherry pie'],
    ]);
  });

  const upper = task('C', { summary: 'Dishes' });
  const first = task('a', { summary: 'DISHES' });
  const second = task('b', { summary: 'dishes' });

  test.each([
    ['in order', [upper, first, second]],
    ['backwards', [second, first, upper]],
  ])('goes by uid, in code unit order, between titles that differ only in case, sent %s', (_, tasks) => {
    expect(titlesOf(dashboardOf(household(tasks), today, 'dan'))).toEqual([['Dishes', 'DISHES', 'dishes']]);
  });

  const inGarden = task('dishes', { list_id: 'garden', blocked_reason: 'garden', state: 'blocked' });
  const inHouse = task('dishes', { list_id: 'house', blocked_reason: 'house', state: 'blocked' });

  test.each([
    ['in order', [inGarden, inHouse]],
    ['backwards', [inHouse, inGarden]],
  ])('goes by list last, between two tasks with the same uid, sent %s', (_, tasks) => {
    const view = dashboardOf(household(tasks), today, 'dan');

    expect(cardsOf(view).map((card) => card.needs)).toEqual(['Needs: garden', 'Needs: house']);
  });

  test('does not go by the time of day', () => {
    const tasks = [
      task('1', { summary: 'b', due: '2027-01-12T09:00:00-08:00' }),
      task('2', { summary: 'c', due: '2027-01-12' }),
      task('3', { summary: 'a', due: '2027-01-12T17:00:00-08:00' }),
    ];

    expect(titlesOf(dashboardOf(household(tasks), today, 'dan'))).toEqual([['a', 'b', 'c']]);
  });

  test('does not go by the state', () => {
    const tasks = [task('c', { state: 'in-progress' }), task('b', { state: 'blocked' }), task('a')];

    expect(titlesOf(dashboardOf(household(tasks), today, 'dan'))).toEqual([['a', 'b', 'c']]);
  });
});

describe('a card', () => {
  const cardFor = (fields: Partial<Task>, members = MEMBERS, me = 'dan') =>
    cardsOf(dashboardOf(household([task('dishes', fields)], members), today, me))[0]!;

  test("has the task's title", () => {
    expect(cardFor({ summary: 'Do the dishes' }).title).toBe('Do the dishes');
  });

  test('has a key that stays when the task changes', () => {
    expect(cardFor({ summary: 'Dry the dishes', state: 'blocked' }).key).toBe(cardFor({}).key);
  });

  test('has a key of its own for the same uid in another list', () => {
    expect(cardFor({ list_id: 'garden' }).key).not.toBe(cardFor({ list_id: 'house' }).key);
  });

  test.each([
    [null, 'To do'],
    ['in-progress', 'In progress'],
    ['blocked', 'Blocked'],
  ] as const)('marks a task in state %s as "%s"', (state, mark) => {
    expect(cardFor({ state }).mark).toBe(mark);
  });

  test('says what a blocked task needs', () => {
    expect(cardFor({ state: 'blocked', blocked_reason: 'Filter is on order' }).needs).toBe('Needs: Filter is on order');
  });

  test.each([
    ['a blocked task without a reason', 'blocked', null],
    ['a task in progress that still has a reason', 'in-progress', 'Filter is on order'],
    ['a task to do that still has a reason', null, 'Filter is on order'],
  ] as const)('says nothing is needed by %s', (_, state, blocked_reason) => {
    expect(cardFor({ state, blocked_reason }).needs).toBeUndefined();
  });

  test.each([
    ['2027-01-10', { label: '2d late', late: true }],
    ['2027-01-11', { label: '1d late', late: true }],
    ['2027-01-12', undefined],
    ['2027-01-13', { label: 'Tomorrow', late: false }],
    ['2027-01-14', { label: 'In 2 days', late: false }],
    [null, undefined],
  ])('labels a task due %s', (due, label) => {
    expect(cardFor({ due }).due).toEqual(label);
  });

  test("is the assignee's, and marked as own when that is the signed-in member", () => {
    expect(cardFor({ assignee: 'dan' }).assignee).toEqual({ name: 'Dan', initial: 'D', own: true });
  });

  test("is not marked as own when it is somebody else's", () => {
    expect(cardFor({ assignee: 'teela' }).assignee).toEqual({ name: 'Teela', initial: 'T', own: false });
  });

  test.each([
    ['émile', 'É'],
    // A letter outside the basic plane, which is two code units.
    ['𐐨da', '𐐀'],
  ])('takes the first letter of the name %s, as a capital', (name, initial) => {
    expect(cardFor({ assignee: 'dan' }, [{ id: 'dan', name }]).assignee?.initial).toBe(initial);
  });

  test.each([
    ['nobody has', null],
    ['a removed member still has', 'kim'],
  ])('has no assignee for a task that %s', (_, assignee) => {
    expect(cardFor({ assignee }).assignee).toBeUndefined();
  });
});
