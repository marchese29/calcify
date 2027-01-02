// The dashboard's list on an iPhone: its groups and cards, the Mine tab, and another member's changes arriving live.
import type { Locator } from '@playwright/test';

import { dan, expect, signIn, test as base } from './fixtures.js';
import pinned from './today.json' with { type: 'json' };

interface OtherSession {
  add: (summary: string) => Promise<void>;
  change: (fields: { summary: string; state: 'in-progress' }) => Promise<void>;
  complete: () => Promise<void>;
  reopen: () => Promise<void>;
  remove: () => Promise<void>;
}

const test = base.extend<{ teela: OtherSession }>({
  // Teela, signed in to a second browser session, with one task of her own. Teardown deletes it, pass or fail.
  teela: async ({ browser }, use) => {
    const context = await browser.newContext();
    const page = await context.newPage();
    await page.clock.setFixedTime(`${pinned.today}T12:00:00-08:00`);
    await signIn(page, { sub: 'teela' });

    let task: { uid: string; etag: string; completed: boolean } | undefined;
    const send = async (method: string, path: string, data?: object) => {
      const headers: Record<string, string> = task ? { 'If-Match': task.etag } : {};
      const response = await page.request.fetch(`/api/lists/house/tasks${path}`, { method, headers, data });
      expect(response.ok()).toBe(true);
      return response;
    };
    const write = async (method: string, path: string, data?: object) => {
      const { uid, etag }: { uid: string; etag: string } = await (await send(method, path, data)).json();
      task = { uid, etag, completed: path.endsWith('/complete') };
    };
    const session: OtherSession = {
      add: (summary) => write('POST', '', { summary, due: pinned.today, assignee: 'teela' }),
      change: (fields) => write('PATCH', `/${task!.uid}`, fields),
      complete: () => write('POST', `/${task!.uid}/complete`),
      reopen: () => write('POST', `/${task!.uid}/reopen`),
      remove: async () => {
        await send('DELETE', `/${task!.uid}`);
        task = undefined;
      },
    };

    await use(session);

    // Only an open task can be deleted.
    if (task?.completed) await session.reopen();
    if (task) await session.remove();
    await context.close();
  },
});

// A card's two images: how far the task has got, and who has it.
const expectCircles = async (card: Locator, mark: string, who: string) => {
  await expect(card.getByRole('img', { name: mark, exact: true })).toBeVisible();
  await expect(card.getByRole('img', { name: who, exact: true })).toBeVisible();
};

test('a member reads the dashboard, narrows it to their own and sees changes appear in place', async ({
  page,
  teela,
}) => {
  const headings = page.getByRole('heading', { level: 2 });
  const cardsUnder = (heading: string) => page.getByRole('list', { name: heading, exact: true }).getByRole('listitem');
  const more = page.getByRole('button', { name: /^\+\d+ more$/ });
  const household = page.getByRole('button', { name: 'Household' });

  await signIn(page, dan);
  await expect(household).toHaveAttribute('aria-pressed', 'true');
  await expect(headings).toHaveText(['Overdue · 1', 'Today · 2', 'Coming up · 5', 'Done today · 2', 'No deadline · 1']);

  const overdue = cardsUnder('Overdue · 1');
  await expect(overdue).toHaveText(['Water the plants2d late']);
  await expectCircles(overdue, 'To do', 'Unassigned');

  // A card's whole text: its title, its "Needs:" line, its due label and the initial of who has it.
  const today = cardsUnder('Today · 2');
  await expect(today).toHaveText(['Take out trash and recyclingD', 'Clean the litter boxT']);
  await expectCircles(today.nth(0), 'To do', 'Assigned to Dan');
  await expectCircles(today.nth(1), 'In progress', 'Assigned to Teela');

  const comingUp = cardsUnder('Coming up · 5');
  const firstThree = [
    'Replace HVAC filterNeeds: Filter is on orderTomorrow',
    'Vacuum the living roomIn 2 daysD',
    'Wash the beddingIn 4 daysT',
  ];
  await expect(comingUp).toHaveText(firstThree);
  await expectCircles(comingUp.nth(0), 'Blocked', 'Unassigned');
  await expect(more).toHaveText('+2 more');

  await more.click();
  await expect(comingUp).toHaveText([...firstThree, 'Change the water filterIn 5 daysD', 'Clean the guttersIn 6 days']);
  await expect(more).toHaveCount(0);

  const done = cardsUnder('Done today · 2');
  await expect(done).toHaveText(['Feed the cat8:05 AMT', 'Empty the dishwasher9:40 AMD']);
  await expectCircles(done.nth(0), 'Done', 'Assigned to Teela');
  await expectCircles(done.nth(1), 'Done', 'Assigned to Dan');
  await expect(cardsUnder('No deadline · 1')).toHaveText(['Fix the garden gateT']);

  await page.getByRole('button', { name: 'Mine' }).click();
  await expect(headings).toHaveText(['Today · 1', 'Coming up · 2', 'Done today · 1']);
  await expect(cardsUnder('Today · 1')).toHaveText(['Take out trash and recyclingD']);
  await expect(cardsUnder('Coming up · 2')).toHaveText([
    'Vacuum the living roomIn 2 daysD',
    'Change the water filterIn 5 daysD',
  ]);
  await expect(cardsUnder('Done today · 1')).toHaveText(['Empty the dishwasher9:40 AMD']);
  await expect(more).toHaveCount(0);

  await household.click();
  await expect(overdue).toHaveCount(1);
  await expect(today).toHaveCount(2);

  const todayOfThree = cardsUnder('Today · 3');
  const added = ['Take out trash and recyclingD', 'Clean the litter boxT', 'Mop the kitchenT'];
  await teela.add('Mop the kitchen');
  await expect(todayOfThree).toHaveText(added);

  const renamed = ['Take out trash and recyclingD', 'Clean the litter boxT', 'Mop the kitchen floorT'];
  await teela.change({ summary: 'Mop the kitchen floor', state: 'in-progress' });
  await expect(todayOfThree).toHaveText(renamed);
  await expectCircles(todayOfThree.nth(2), 'In progress', 'Assigned to Teela');

  await teela.complete();
  await expect(today).toHaveCount(2);
  const doneOfThree = cardsUnder('Done today · 3');
  // Its time is the server's clock, which runs on from noon.
  await expect(doneOfThree).toHaveText([
    'Feed the cat8:05 AMT',
    'Empty the dishwasher9:40 AMD',
    /^Mop the kitchen floor\d{1,2}:\d\d [AP]MT$/,
  ]);
  await expectCircles(doneOfThree.nth(2), 'Done', 'Assigned to Teela');

  await teela.reopen();
  await expect(todayOfThree).toHaveText(renamed);
  await expect(done).toHaveCount(2);

  await teela.remove();
  await expect(today).toHaveCount(2);
  await expect(done).toHaveCount(2);
  await expect(page.getByRole('listitem').filter({ hasText: 'Mop the kitchen' })).toHaveCount(0);
});
