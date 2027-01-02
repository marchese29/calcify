// What the browser tests share: the stack's pinned day, signing in as one of its members, and holding the Duo.
import { test as base, expect, type Page } from '@playwright/test';
import pinned from './today.json' with { type: 'json' };

// The sample household's members, from tests/support/household.py.
export const dan = { sub: 'dan', name: 'Dan' };

export const test = base.extend<{ homeScreen: boolean }>({
  // Whether the app is opened from the iPhone's home screen: `test.use({ homeScreen: true })`.
  homeScreen: [false, { option: true }],
  page: async ({ page, homeScreen }, use) => {
    // The server's day is pinned, so the browser's must be too. The offset is the household's in winter.
    await page.clock.setFixedTime(`${pinned.today}T12:00:00-08:00`);
    // What the iPhone says, before the app reads it.
    if (homeScreen) await page.addInitScript(() => Object.defineProperty(navigator, 'standalone', { value: true }));
    await use(page);
  },
});

export { expect };

// The screen in one of the Duo's positions, with the strips the phone reserves at its edges.
export interface DuoPosition {
  width: number;
  height: number;
  // How much shorter than the screen the phone says its window is.
  shortBy: number;
  strips: { top: number; right: number; bottom: number; left: number };
}

// Measured on the device: STYLE.md's Real devices.
export const duo = {
  foldedUpright: { width: 461, height: 678, shortBy: 0, strips: { top: 0, right: 84, bottom: 34, left: 0 } },
  foldedSideways: { width: 678, height: 461, shortBy: 0, strips: { top: 0, right: 0, bottom: 34, left: 84 } },
  openSideways: { width: 951, height: 669, shortBy: 0, strips: { top: 0, right: 84, bottom: 34, left: 0 } },
  openUpright: { width: 669, height: 951, shortBy: 0, strips: { top: 82, right: 0, bottom: 34, left: 0 } },
  openUprightShort: { width: 669, height: 951, shortBy: 82, strips: { top: 82, right: 0, bottom: 34, left: 0 } },
} satisfies Record<string, DuoPosition>;

// Gives the window a position's size and strips. A later navigation or change of size may drop them, so call it
// once the page is up.
export async function holdDuo(page: Page, { width, height, shortBy, strips }: DuoPosition) {
  await page.setViewportSize({ width, height: height - shortBy });
  const session = await page.context().newCDPSession(page);
  await session.send('Emulation.setSafeAreaInsetsOverride', { insets: strips });
  // `100vh` stays the screen's height, while what is pinned to the window ends at the height reported.
  await session.send('Emulation.setSmallViewportHeightDifferenceOverride', { difference: shortBy });
}

export async function signIn(page: Page, member: { sub: string }) {
  await page.goto('/auth/login');
  await page.getByRole('button', { name: `Authorize as ${member.sub}` }).click();
  await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible();
}
