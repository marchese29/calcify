// The dashboard on the Duo: where the nav, the tabs and the cards are as the phone turns and unfolds.
import type { Locator } from '@playwright/test';

import { dan, expect, signIn, test } from './fixtures.js';

// The folded Duo, upright.
test.use({ viewport: { width: 466, height: 678 } });

interface Edges {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

const rect = async (locator: Locator): Promise<Edges> => {
  const box = await locator.boundingBox();
  expect(box).not.toBeNull();
  const { x, y, width, height } = box!;
  return { left: x, right: x + width, top: y, bottom: y + height };
};

// Places are compared to within a pixel.
const expectSame = (actual: number, expected: number) => expect(Math.abs(actual - expected)).toBeLessThanOrEqual(1);
const expectNoMore = (actual: number, limit: number) => expect(actual).toBeLessThanOrEqual(limit + 1);
const expectMore = (actual: number, limit: number) => expect(actual).toBeGreaterThan(limit + 1);

const expectApart = (a: Edges, b: Edges) =>
  expect(a.right <= b.left + 1 || b.right <= a.left + 1 || a.bottom <= b.top + 1 || b.bottom <= a.top + 1).toBe(true);

// The expectations below retry, as the layout may not have followed a change of size yet.
const eventually = (check: () => Promise<void>) => expect(check).toPass({ timeout: 5_000 });

const expectSideBySide = (left: Locator, right: Locator) =>
  eventually(async () => {
    const [a, b] = [await rect(left), await rect(right)];
    expectSame(a.top, b.top);
    expectNoMore(a.right, b.left);
  });

const expectOneAboveTheOther = (above: Locator, below: Locator) =>
  eventually(async () => {
    const [a, b] = [await rect(above), await rect(below)];
    expectSame(a.left, b.left);
    expectNoMore(a.bottom, b.top);
  });

// The phone takes no taps in the top strip, which Chromium can be given but does not enforce.
test('on the open Duo held upright, from the home screen, only the title is in the top strip', async ({ page }) => {
  const strip = 82;
  const title = page.getByRole('heading', { level: 1 });
  const tabs = page.getByRole('group', { name: 'Whose chores' });
  const filter = page.getByRole('button', { name: 'Sort and group' });
  const link = (name: string) => page.getByRole('navigation').getByRole('link', { name, exact: true });
  const session = await page.context().newCDPSession(page);
  const setStrips = (top: number) =>
    session.send('Emulation.setSafeAreaInsetsOverride', { insets: { top, bottom: 34 } });

  await page.addInitScript(() => Object.defineProperty(navigator, 'standalone', { value: true }));
  await page.setViewportSize({ width: 669, height: 951 });
  await setStrips(strip);
  await signIn(page, dan);

  let inStrip!: Edges;
  await eventually(async () => {
    inStrip = await rect(title);
    expectNoMore(inStrip.bottom, strip);
    for (const control of [tabs, filter]) expect((await rect(control)).top).toBeGreaterThanOrEqual(strip);
  });

  // A screen with nothing beside its title has it at the same height.
  await link('All chores').click();
  await expect(title).toHaveText('All chores');
  await eventually(async () => expectSame((await rect(title)).top, inStrip.top));

  // As in Safari, with no top strip: one row, and a title of two words stays on one line.
  await setStrips(0);
  await eventually(async () => expectSame((await rect(title)).bottom - (await rect(title)).top, 44));
  await link('Dashboard').click();
  await expectSideBySide(title, filter);
});

test('a member reads the dashboard on the Duo, folded, turned and unfolded', async ({ page }) => {
  const nav = page.getByRole('navigation');
  const links = nav.getByRole('link');
  const link = (name: string) => nav.getByRole('link', { name, exact: true });
  const current = nav.locator('[aria-current="page"]');
  const title = page.getByRole('heading', { level: 1 });
  const headings = page.getByRole('heading', { level: 2 });
  const tabs = page.getByRole('group', { name: 'Whose chores' });
  const tab = (name: string) => tabs.getByRole('button', { name, exact: true });
  const list = page.getByRole('main');
  const cards = list.getByRole('listitem');
  const card = (name: string) => cards.filter({ hasText: name });
  const cardsUnder = (heading: string) => page.getByRole('list', { name: heading, exact: true }).getByRole('listitem');
  const more = page.getByRole('button', { name: '+2 more' });
  const names = ['Dashboard', 'All chores', 'New', 'Admin'];
  const allGroups = ['Overdue · 1', 'Today · 2', 'Coming up · 5', 'Done today · 2', 'No deadline · 1'];

  // The one nav there is lies along an edge of the window: a rail of icons down a side, or labelled along the bottom.
  const expectNav = async (edge: 'right' | 'left' | 'bottom') => {
    await expect(nav).toHaveCount(1);
    await eventually(async () => {
      const { width, height } = page.viewportSize()!;
      const box = await rect(nav);
      expectSame(box.bottom, height);
      if (edge === 'bottom') {
        expectSame(box.left, 0);
        expectSame(box.right, width);
        expectMore(box.top, 0);
      } else {
        expectSame(box.top, 0);
        if (edge === 'right') {
          expectSame(box.right, width);
          expectMore(box.left, 0);
        } else {
          expectSame(box.left, 0);
          expectMore(width, box.right);
        }
      }
    });
    for (const name of names) {
      await expect(link(name)).toBeVisible();
      await expect(nav.getByText(name, { exact: true })).toBeVisible({ visible: edge === 'bottom' });
    }
    await expect(links).toHaveCount(names.length);
  };

  const expectNoSidewaysScroll = () =>
    eventually(async () => {
      for (const scroller of [page.locator('html'), list]) {
        const { scrollWidth, clientWidth } = await scroller.evaluate((element) => ({
          scrollWidth: element.scrollWidth,
          clientWidth: element.clientWidth,
        }));
        expect(scrollWidth).toBeLessThanOrEqual(clientWidth);
      }
    });

  const expectTabsBesideTitle = () =>
    eventually(async () => {
      const [heading, group] = [await rect(title), await rect(tabs)];
      expectNoMore(heading.right, group.left);
      expectMore(heading.bottom, group.top);
      expectMore(group.bottom, heading.top);
    });

  await signIn(page, dan);
  await expect(tab('Household')).toHaveAttribute('aria-pressed', 'true');
  await expect(headings).toHaveText(allGroups);
  await expect(current).toHaveAccessibleName('Dashboard');
  await expectNav('right');

  // One column, left of the nav.
  await expect(cards).toHaveCount(9);
  await eventually(async () => {
    const edge = (await rect(nav)).left;
    const boxes = await Promise.all((await cards.all()).map(rect));
    boxes.forEach((box, index) => {
      expectSame(box.left, boxes[0]!.left);
      expectNoMore(box.right, edge);
      if (index > 0) expectNoMore(boxes[index - 1]!.bottom, box.top);
    });
  });
  await expectNoSidewaysScroll();

  const plants = card('Water the plants');
  const parts = [
    plants.getByText('Water the plants', { exact: true }),
    plants.getByText('2d late', { exact: true }),
    plants.getByRole('img', { name: 'Unassigned', exact: true }),
  ];
  for (const part of parts) await expect(part).toBeVisible();
  await eventually(async () => {
    const outer = await rect(plants);
    const inner = await Promise.all(parts.map(rect));
    inner.forEach((box, index) => {
      expectNoMore(outer.left, box.left);
      expectNoMore(outer.top, box.top);
      expectNoMore(box.right, outer.right);
      expectNoMore(box.bottom, outer.bottom);
      for (const other of inner.slice(index + 1)) expectApart(box, other);
    });
  });

  await link('All chores').click();
  await expect(title).toHaveText('All chores');
  await expect(current).toHaveAccessibleName('All chores');
  await expectNav('right');
  await link('Dashboard').click();
  await expect(headings).toHaveText(allGroups);

  // Turned sideways.
  await page.setViewportSize({ width: 678, height: 466 });
  await expectNav('left');
  await expectTabsBesideTitle();
  const trash = card('Take out trash and recycling');
  const litter = card('Clean the litter box');
  await expectSideBySide(trash, litter);
  await eventually(async () => {
    const [button, left, right] = [await rect(more), await rect(trash), await rect(litter)];
    expectSame(button.left, left.left);
    expectSame(button.right, right.right);
  });
  await expect(cardsUnder('Done today · 2')).toHaveText([/^Feed the cat/, /^Empty the dishwasher/]);
  await expectSideBySide(card('Feed the cat'), card('Empty the dishwasher'));
  await expectNoSidewaysScroll();

  await tab('Mine').click();
  await expect(cardsUnder('Today · 1')).toHaveText([/^Take out trash and recycling/]);
  await expect(cardsUnder('Coming up · 2')).toHaveText([/^Vacuum the living room/, /^Change the water filter/]);
  const vacuum = card('Vacuum the living room');
  const filter = card('Change the water filter');
  await expectSideBySide(vacuum, filter);

  // Unfolded.
  await page.setViewportSize({ width: 626, height: 890 });
  await expectNav('bottom');
  await expect(tab('Mine')).toHaveAttribute('aria-pressed', 'true');
  await expectSideBySide(vacuum, filter);
  await expectTabsBesideTitle();

  // The iPhone's size.
  await page.setViewportSize({ width: 393, height: 852 });
  await expectNav('bottom');
  await eventually(async () => {
    expectNoMore((await rect(title)).bottom, (await rect(tabs)).top);
  });
  await expectOneAboveTheOther(vacuum, filter);
});
