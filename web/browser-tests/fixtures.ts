// What the browser tests share: the stack's pinned day, and signing in as one of its members.
import { test as base, expect, type Page } from '@playwright/test';
import pinned from './today.json' with { type: 'json' };

// The sample household's members, from tests/support/household.py.
export const dan = { sub: 'dan', name: 'Dan' };

// The household's timezone, from tests/support/calcify_config.py.
export const timezone = 'America/Los_Angeles';

export const test = base.extend({
  timezoneId: timezone,
  // The server's day is pinned, so the browser's must be too.
  page: async ({ page }, use) => {
    await page.clock.setFixedTime(`${pinned.today}T12:00:00-08:00`);
    await use(page);
  },
});

export { expect };

export async function signIn(page: Page, member: { sub: string }) {
  await page.goto('/auth/login');
  await page.getByRole('button', { name: `Authorize as ${member.sub}` }).click();
  // Exact, as the server's own placeholder page is headed "calcify".
  await expect(page.getByRole('heading', { name: 'Calcify', exact: true })).toBeVisible();
}
