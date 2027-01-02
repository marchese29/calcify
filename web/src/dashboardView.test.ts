import { afterEach, describe, expect, test, vi } from 'vitest';

import type { FinishedTask, Member, Snapshot, Task } from './api/types';
import { dashboardOf, type Card, type DashboardView, type OpenCard } from './dashboardView';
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

/** A task done at `finished_at`, as the answer for the finished tasks has it. */
function done(uid: string, finished_at: string, fields: Partial<Task> = {}): FinishedTask {
  return { ...task(uid, { status: 'COMPLETED', completed: finished_at, ...fields }), finished_at };
}

const doneToday = (...finished: FinishedTask[]): Today => ({ day: '2027-01-12', finished });

/** The groups of a view that has to be one of groups. */
function groupsOf(view: DashboardView) {
  if (view.kind !== 'groups') throw new Error(`The view is ${view.kind}`);
  return view.groups;
}

const titlesOf = (view: DashboardView) => groupsOf(view).map((group) => group.cards.map((card) => card.title));

const cardsOf = (view: DashboardView): Card[] => groupsOf(view).flatMap((group) => group.cards);

/** The cards of a view in which no task is done. */
function openCardsOf(view: DashboardView): OpenCard[] {
  return cardsOf(view).map((card) => {
    if (card.mark === 'Done') throw new Error(`${card.title} is done`);
    return card;
  });
}

describe('loading and empty', () => {
  test('is loading before there is a household', () => {
    expect(dashboardOf(undefined, today, 'dan', false, 'household')).toEqual({ kind: 'loading' });
  });

  test('is loading before there is a day', () => {
    expect(dashboardOf(household([task('dishes')]), undefined, 'dan', false, 'household')).toEqual({ kind: 'loading' });
  });

  test('is loading with nothing open while the finished tasks are unknown', () => {
    const view = dashboardOf(household([]), { day: '2027-01-12', finished: undefined }, 'dan', false, 'household');

    expect(view).toEqual({ kind: 'loading' });
  });

  test('is empty with nothing open and nothing finished', () => {
    const view = dashboardOf(household([]), today, 'dan', false, 'household');

    expect(view).toEqual({ kind: 'empty', text: 'Nothing to do.' });
  });

  test('shows only Done today with nothing open and something done', () => {
    const view = dashboardOf(
      household([]),
      doneToday(done('dishes', '2027-01-12T09:00:00-08:00')),
      'dan',
      false,
      'household',
    );

    expect(groupsOf(view).map((group) => group.heading)).toEqual(['Done today · 1']);
  });

  test('shows the open tasks, and no Done today, without waiting for the finished ones', () => {
    const view = dashboardOf(
      household([task('dishes')]),
      { day: '2027-01-12', finished: undefined },
      'dan',
      false,
      'household',
    );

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

    const finished = doneToday(
      done('fed', '2027-01-12T08:05:00-08:00'),
      done('emptied', '2027-01-12T09:40:00-08:00', { list_id: 'garden' }),
    );

    const view = dashboardOf(household(tasks), finished, 'dan', false, 'household');

    expect(groupsOf(view).map((group) => [group.name, group.heading, group.cards.map((card) => card.title)])).toEqual([
      ['Overdue', 'Overdue · 1', ['late']],
      ['Today', 'Today · 1', ['now']],
      ['Coming up', 'Coming up · 2', ['tomorrow', 'later']],
      ['Done today', 'Done today · 2', ['fed', 'emptied']],
      ['No deadline', 'No deadline · 1', ['someday']],
    ]);
  });

  test('leaves out a group with nothing in it', () => {
    const view = dashboardOf(
      household([task('someday'), task('late', { due: '2027-01-11' })]),
      today,
      'dan',
      false,
      'household',
    );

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

    const view = dashboardOf(household([task('dishes', { due })]), today, 'dan', false, 'household');

    expect(groupsOf(view).map((each) => each.name)).toEqual([group]);
  });

  test.each(['Pacific/Kiritimati', 'Pacific/Pago_Pago'])(
    'takes a date as the day it is, with the browser in %s',
    (browser) => {
      vi.stubEnv('TZ', browser);

      const view = dashboardOf(household([task('dishes', { due: '2027-01-12' })]), today, 'dan', false, 'household');

      expect(groupsOf(view).map((each) => each.name)).toEqual(['Today']);
    },
  );
});

describe('Mine', () => {
  /** A task of each member's, and one of nobody's, in every group. */
  const tasks = [
    task("dan's late", { due: '2027-01-11', assignee: 'dan' }),
    task("teela's late", { due: '2027-01-11', assignee: 'teela' }),
    task("nobody's late", { due: '2027-01-11' }),
    task("dan's now", { due: '2027-01-12', assignee: 'dan' }),
    task("teela's now", { due: '2027-01-12', assignee: 'teela' }),
    task("nobody's now", { due: '2027-01-12' }),
    task("dan's next", { due: '2027-01-13', assignee: 'dan' }),
    task("teela's next", { due: '2027-01-13', assignee: 'teela' }),
    task("nobody's next", { due: '2027-01-13' }),
    task("dan's someday", { assignee: 'dan' }),
    task("teela's someday", { assignee: 'teela' }),
    task("nobody's someday"),
  ];
  const finished = doneToday(
    done("dan's done", '2027-01-12T08:00:00-08:00', { assignee: 'dan' }),
    done("teela's done", '2027-01-12T09:00:00-08:00', { assignee: 'teela' }),
    done("nobody's done", '2027-01-12T10:00:00-08:00'),
  );

  test.each([
    [
      'dan',
      [
        ['Overdue · 1', ["dan's late"]],
        ['Today · 1', ["dan's now"]],
        ['Coming up · 1', ["dan's next"]],
        ['Done today · 1', ["dan's done"]],
        ['No deadline · 1', ["dan's someday"]],
      ],
    ],
    [
      'teela',
      [
        ['Overdue · 1', ["teela's late"]],
        ['Today · 1', ["teela's now"]],
        ['Coming up · 1', ["teela's next"]],
        ['Done today · 1', ["teela's done"]],
        ['No deadline · 1', ["teela's someday"]],
      ],
    ],
  ])("shows only %s's tasks in every group, done ones included, and counts those", (me, expected) => {
    const view = dashboardOf(household(tasks), finished, me, false, 'mine');

    expect(groupsOf(view).map((group) => [group.heading, group.cards.map((card) => card.title)])).toEqual(expected);
  });

  const coming = (uid: string, assignee: string | null) => task(uid, { due: '2027-01-13', assignee });
  const mine = [coming('a', 'dan'), coming('b', 'dan'), coming('c', 'dan')];
  const others = [coming('d', 'teela'), coming('e', null)];

  test.each([
    ['Coming up · 3', mine, undefined],
    ['Coming up · 4', [...mine, coming('f', 'dan')], '+1 more'],
  ])('cuts Coming up by the tasks it shows, as "%s", and not by the others', (heading, own, more) => {
    const view = dashboardOf(household([...own, ...others]), today, 'dan', false, 'mine');

    expect(groupsOf(view).map((group) => [group.heading, group.cards.length, group.more])).toEqual([
      [heading, 3, more],
    ]);
  });

  const othersDay = doneToday(done('fed', '2027-01-12T09:00:00-08:00', { assignee: 'teela' }));

  test("says that nothing is the member's own when all there is belongs to others or to nobody", () => {
    const view = dashboardOf(household(others), othersDay, 'dan', false, 'mine');

    expect(view).toEqual({ kind: 'empty', text: 'Nothing of yours to do.' });
  });

  test('is loading with nothing of its own open while the finished tasks are unknown', () => {
    const view = dashboardOf(household(others), { day: '2027-01-12', finished: undefined }, 'dan', false, 'mine');

    expect(view).toEqual({ kind: 'loading' });
  });
});

describe('Coming up, cut', () => {
  const first = task('first', { due: '2027-01-13' });
  const second = task('second', { due: '2027-01-14' });
  const third = task('third', { due: '2027-01-15' });
  const fourth = task('fourth', { due: '2027-01-17' });
  const fifth = task('fifth', { due: '2027-01-18' });

  /** The one group of a view of these tasks, as its heading, its titles and its button. */
  function comingUp(tasks: Task[], open: boolean) {
    const [group] = groupsOf(dashboardOf(household(tasks), today, 'dan', open, 'household'));
    return [group!.heading, group!.cards.map((card) => card.title), group!.more];
  }

  test.each([
    ['Coming up · 1', [first], ['first']],
    ['Coming up · 3', [first, second, third], ['first', 'second', 'third']],
  ])('shows all the cards under "%s", with no button', (heading, tasks, titles) => {
    expect(comingUp(tasks, false)).toEqual([heading, titles, undefined]);
  });

  test('shows the first three of four by the order, and counts all four', () => {
    expect(comingUp([fourth, third, second, first], false)).toEqual([
      'Coming up · 4',
      ['first', 'second', 'third'],
      '+1 more',
    ]);
  });

  test('says how many are left out', () => {
    expect(comingUp([fifth, fourth, third, second, first], false)).toEqual([
      'Coming up · 5',
      ['first', 'second', 'third'],
      '+2 more',
    ]);
  });

  test('shows them all, with no button, once opened', () => {
    expect(comingUp([fifth, fourth, third, second, first], true)).toEqual([
      'Coming up · 5',
      ['first', 'second', 'third', 'fourth', 'fifth'],
      undefined,
    ]);
  });

  test('cuts no other group', () => {
    const tasks = [
      ...['a', 'b', 'c', 'd'].map((uid) => task(`late ${uid}`, { due: '2027-01-11' })),
      ...['a', 'b', 'c', 'd'].map((uid) => task(`now ${uid}`, { due: '2027-01-12' })),
      ...['a', 'b', 'c', 'd'].map((uid) => task(`someday ${uid}`)),
    ];
    const finished = doneToday(...['a', 'b', 'c', 'd'].map((uid) => done(uid, '2027-01-12T09:00:00-08:00')));

    const view = dashboardOf(household(tasks), finished, 'dan', false, 'household');

    expect(groupsOf(view).map((group) => [group.name, group.cards.length, group.more])).toEqual([
      ['Overdue', 4, undefined],
      ['Today', 4, undefined],
      ['Done today', 4, undefined],
      ['No deadline', 4, undefined],
    ]);
  });
});

describe('order', () => {
  test('goes by due day before anything else', () => {
    const tasks = [
      task('a', { due: '2027-01-11', assignee: 'dan' }),
      task('b', { due: '2027-01-10', assignee: 'teela' }),
    ];

    expect(titlesOf(dashboardOf(household(tasks), today, 'dan', false, 'household'))).toEqual([['b', 'a']]);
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

    expect(titlesOf(dashboardOf(household(tasks), today, me, false, 'household'))).toEqual([titles]);
  });

  test("puts a member's own tasks first among those with no deadline too", () => {
    const tasks = [task('a', { assignee: 'teela' }), task('b', { assignee: 'dan' })];

    expect(titlesOf(dashboardOf(household(tasks), today, 'dan', false, 'household'))).toEqual([['b', 'a']]);
  });

  test('goes by title, ignoring case, among tasks that are equal so far', () => {
    const tasks = [
      task('1', { summary: 'cherry' }),
      task('2', { summary: 'banana' }),
      task('3', { summary: 'Cherry pie' }),
      task('4', { summary: 'Apple' }),
    ];

    expect(titlesOf(dashboardOf(household(tasks), today, 'dan', false, 'household'))).toEqual([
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
    expect(titlesOf(dashboardOf(household(tasks), today, 'dan', false, 'household'))).toEqual([
      ['Dishes', 'DISHES', 'dishes'],
    ]);
  });

  const inGarden = task('dishes', { list_id: 'garden', blocked_reason: 'garden', state: 'blocked' });
  const inHouse = task('dishes', { list_id: 'house', blocked_reason: 'house', state: 'blocked' });

  test.each([
    ['in order', [inGarden, inHouse]],
    ['backwards', [inHouse, inGarden]],
  ])('goes by list last, between two tasks with the same uid, sent %s', (_, tasks) => {
    const view = dashboardOf(household(tasks), today, 'dan', false, 'household');

    expect(openCardsOf(view).map((card) => card.needs)).toEqual(['Needs: garden', 'Needs: house']);
  });

  test('does not go by the time of day', () => {
    const tasks = [
      task('1', { summary: 'b', due: '2027-01-12T09:00:00-08:00' }),
      task('2', { summary: 'c', due: '2027-01-12' }),
      task('3', { summary: 'a', due: '2027-01-12T17:00:00-08:00' }),
    ];

    expect(titlesOf(dashboardOf(household(tasks), today, 'dan', false, 'household'))).toEqual([['a', 'b', 'c']]);
  });

  test('does not go by the state', () => {
    const tasks = [task('c', { state: 'in-progress' }), task('b', { state: 'blocked' }), task('a')];

    expect(titlesOf(dashboardOf(household(tasks), today, 'dan', false, 'household'))).toEqual([['a', 'b', 'c']]);
  });
});

describe('the order of done tasks', () => {
  // 09:00, 10:00 and 11:00 in Los Angeles, written with offsets that put the text in another order.
  const nine = done('c', '2027-01-12T17:00:00Z', { summary: 'c' });
  const ten = done('b', '2027-01-12T10:00:00-08:00', { summary: 'b' });
  const eleven = done('a', '2027-01-12T14:00:00-05:00', { summary: 'a' });

  test.each([
    ['in order', [nine, ten, eleven]],
    ['backwards', [eleven, ten, nine]],
  ])('goes by the moment they were finished, earliest first, sent %s', (_, finished) => {
    const view = dashboardOf(household([]), doneToday(...finished), 'dan', false, 'household');

    expect(titlesOf(view)).toEqual([['c', 'b', 'a']]);
  });

  const at = '2027-01-12T09:00:00-08:00';

  test('goes by title, ignoring case, between tasks finished at the same moment', () => {
    const finished = doneToday(
      done('1', at, { summary: 'cherry' }),
      done('2', at, { summary: 'apple' }),
      done('3', at, { summary: 'Banana' }),
    );

    expect(titlesOf(dashboardOf(household([]), finished, 'dan', false, 'household'))).toEqual([
      ['apple', 'Banana', 'cherry'],
    ]);
  });

  const upper = done('C', at, { summary: 'Dishes' });
  const first = done('a', at, { summary: 'DISHES' });
  const second = done('b', at, { summary: 'dishes' });

  test.each([
    ['in order', [upper, first, second]],
    ['backwards', [second, first, upper]],
  ])('goes by uid between titles that differ only in case, sent %s', (_, finished) => {
    const view = dashboardOf(household([]), doneToday(...finished), 'dan', false, 'household');

    expect(titlesOf(view)).toEqual([['Dishes', 'DISHES', 'dishes']]);
  });

  const inGarden = done('dishes', at, { list_id: 'garden', assignee: 'teela' });
  const inHouse = done('dishes', at, { list_id: 'house', assignee: 'dan' });

  test.each([
    ['in order', [inGarden, inHouse]],
    ['backwards', [inHouse, inGarden]],
  ])('goes by list last, between two tasks with the same uid, sent %s', (_, finished) => {
    const view = dashboardOf(household([]), doneToday(...finished), 'dan', false, 'household');

    expect(cardsOf(view).map((card) => card.assignee?.name)).toEqual(['Teela', 'Dan']);
  });

  test("does not put the signed-in member's own first", () => {
    const finished = doneToday(
      done('a', '2027-01-12T09:00:00-08:00', { assignee: 'teela' }),
      done('b', '2027-01-12T10:00:00-08:00', { assignee: 'dan' }),
    );

    expect(titlesOf(dashboardOf(household([]), finished, 'dan', false, 'household'))).toEqual([['a', 'b']]);
  });
});

describe('a done card', () => {
  const cardFor = (fields: Partial<Task>, finished_at = '2027-01-12T09:40:00-08:00') =>
    cardsOf(dashboardOf(household([]), doneToday(done('dishes', finished_at, fields)), 'dan', false, 'household'))[0]!;

  test('says it is done, when, and who had it', () => {
    expect(cardFor({ summary: 'Empty the dishwasher', assignee: 'dan' })).toEqual({
      key: expect.any(String),
      title: 'Empty the dishwasher',
      mark: 'Done',
      finishedAt: '9:40 AM',
      assignee: { name: 'Dan', initial: 'D', own: true },
    });
  });

  test('has no due label and needs nothing, whatever the task had while open', () => {
    const card = cardFor({ due: '2027-01-10', state: 'blocked', blocked_reason: 'Filter is on order' });

    expect(card.mark).toBe('Done');
    expect(card).not.toHaveProperty('due');
    expect(card).not.toHaveProperty('needs');
  });

  test.each([
    ['America/Los_Angeles', '2027-01-12T16:05:00Z', '8:05 AM'],
    ['America/New_York', '2027-01-12T16:05:00Z', '11:05 AM'],
    ['America/Los_Angeles', '2027-01-12T08:05:00Z', '12:05 AM'],
    ['America/Los_Angeles', '2027-01-12T20:00:00Z', '12:00 PM'],
  ])("gives the time in the household's timezone, %s, for %s, not in the browser's", (timezone, moment, time) => {
    vi.stubEnv('TZ', 'Asia/Tokyo');

    const view = dashboardOf(
      { ...household([]), timezone },
      doneToday(done('dishes', moment)),
      'dan',
      false,
      'household',
    );

    expect(cardsOf(view)[0]).toHaveProperty('finishedAt', time);
  });
});

describe('a card', () => {
  const cardFor = (fields: Partial<Task>, members = MEMBERS, me = 'dan') =>
    openCardsOf(dashboardOf(household([task('dishes', fields)], members), today, me, false, 'household'))[0]!;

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
