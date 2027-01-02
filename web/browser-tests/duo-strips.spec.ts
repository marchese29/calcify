// The frame with the Duo's reserved strips: what can be tapped keeps clear of them, and the list runs to the end of
// the screen.
import type { Page } from '@playwright/test';

import { dan, duo, type DuoPosition, expect, holdDuo, signIn, test } from './fixtures.js';
import { type Edges, eventually, expectApart, expectNoMore, expectSame, lowestBottom, rect } from './geometry.js';

// Where the nav lies. A rail down a side has room kept above its items for the camera, named by a token.
type Nav = { edge: 'bottom' } | { edge: 'left' | 'right'; room: string };

const foldedUpright: Nav = { edge: 'right', room: '--room-rail-upright' };
const foldedSideways: Nav = { edge: 'left', room: '--room-rail-sideways' };
const bottom: Nav = { edge: 'bottom' };

// How far in from the right the clock and its pill reach with a timer running, open and upright. Measured.
const grownPill = 198;

const token = (page: Page, name: string) =>
  page.locator('html').evaluate((root, property) => {
    const style = root.ownerDocument.defaultView!.getComputedStyle(root);
    return parseFloat(style.getPropertyValue(property));
  }, name);

// The far end of the top strip, where the clock is.
const clock = ({ width, strips }: DuoPosition, reach: number): Edges => ({
  left: width - reach,
  right: width,
  top: 0,
  bottom: strips.top,
});

const expectInside = (box: Edges, area: Edges) => {
  expectNoMore(area.left, box.left);
  expectNoMore(area.top, box.top);
  expectNoMore(box.right, area.right);
  expectNoMore(box.bottom, area.bottom);
};

async function open(page: Page, position: DuoPosition, homeScreen: boolean) {
  await signIn(page, dan);
  await holdDuo(page, position);
  await expect(page.locator('html[data-home-screen]')).toHaveCount(homeScreen ? 1 : 0);
  await expect(page.getByRole('heading', { level: 2 })).toHaveCount(5);
}

async function expectClearOfStrips(page: Page, position: DuoPosition, nav: Nav, scrolls: boolean) {
  const { width, height, strips } = position;
  const rail = page.getByRole('navigation', { name: 'Main' });
  const items = rail.getByRole('link');
  const controls = page.getByRole('banner').getByRole('button');
  const list = page.getByRole('main');
  await expect(items).toHaveCount(4);
  await expect(controls).toHaveCount(3);
  const roomClock = await token(page, '--room-clock');
  const clearBottom = height - strips.bottom;

  await eventually(async () => {
    const navBox = await rect(rail);
    expectSame(navBox.bottom, height);

    // A rail sits in the strip at its edge, below the camera, and is no wider than that strip.
    const itemArea =
      nav.edge === 'bottom'
        ? { left: strips.left, right: width - strips.right, top: strips.top, bottom: clearBottom }
        : { left: navBox.left, right: navBox.right, top: await token(page, nav.room), bottom: clearBottom };
    if (nav.edge !== 'bottom') {
      expectSame(navBox.right - navBox.left, strips[nav.edge]);
      expectSame(navBox[nav.edge], nav.edge === 'left' ? 0 : width);
    }
    for (const item of await items.all()) expectInside(await rect(item), itemArea);

    // The bar's row may sit in the top strip, beside the clock.
    for (const control of await controls.all()) {
      const box = await rect(control);
      expectInside(box, { left: strips.left, right: width - strips.right, top: 0, bottom: clearBottom });
      if (strips.top > 0) expectApart(box, clock(position, roomClock));
    }

    // No band is left under the list.
    expectSame((await rect(list)).bottom, nav.edge === 'bottom' ? navBox.top : height);
  });

  // The last card, or the "more" button after it: in two columns, the last in the page need not be the lowest.
  const entries = list.getByRole('listitem').or(list.getByRole('button'));
  await expect(entries).not.toHaveCount(0);
  const screenPadding = await token(page, '--space-8');

  await list.evaluate((element) => element.scrollTo(0, element.scrollHeight));
  await eventually(async () => {
    expect(await list.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(scrolls);
    const limit = nav.edge === 'bottom' ? (await rect(rail)).top : clearBottom;
    const end = await lowestBottom(entries);
    expectNoMore(end, limit);
    // A list that fits ends wherever its content does, so only a scrolled one has a lower bound.
    if (scrolls) expectSame(limit - end, screenPadding);
  });
}

const positions = [
  { held: 'folded, upright', position: duo.foldedUpright, nav: foldedUpright, scrolls: true },
  { held: 'folded, sideways', position: duo.foldedSideways, nav: foldedSideways, scrolls: true },
  { held: 'open, sideways', position: duo.openSideways, nav: bottom, scrolls: true },
  { held: 'open, upright', position: duo.openUpright, nav: bottom, scrolls: false },
];

for (const homeScreen of [false, true]) {
  test.describe(homeScreen ? 'from the home screen' : 'in Safari', () => {
    test.use({ homeScreen });

    for (const { held, position, nav, scrolls } of positions) {
      test(`keeps clear of the Duo's strips, ${held}`, async ({ page }) => {
        await open(page, position, homeScreen);
        await expectClearOfStrips(page, position, nav, scrolls);
      });
    }
  });
}

test.describe('from the home screen, open and upright', () => {
  test.use({ homeScreen: true });

  test('reaches the end of the screen when the window is reported short', async ({ page }) => {
    await open(page, duo.openUprightShort, true);
    await expectClearOfStrips(page, duo.openUprightShort, bottom, false);
  });

  test('has nothing tappable under the grown clock pill', async ({ page }) => {
    await open(page, duo.openUpright, true);
    const tappable = page.getByRole('button').or(page.getByRole('link'));
    await expect(tappable).not.toHaveCount(0);
    await eventually(async () => {
      for (const target of await tappable.all()) expectApart(await rect(target), clock(duo.openUpright, grownPill));
    });
  });
});
