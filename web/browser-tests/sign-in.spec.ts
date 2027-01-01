import { expect, test } from '@playwright/test';

// The identity provider's user Dana, from tests/support/identity_provider.py.
const dana = { sub: 'sub-7f3a9c', name: 'Dana Tester' };

test('a member signs in and sees the app', async ({ page }) => {
  await page.goto('/auth/login');
  await page.getByRole('button', { name: `Authorize as ${dana.sub}` }).click();

  // Exact, as the server's own placeholder page is headed "calcify".
  await expect(page.getByRole('heading', { name: 'Calcify', exact: true })).toBeVisible();
  // The app's page needs no session, so ask who is signed in.
  const me = await page.request.get('/api/me');
  expect(await me.json()).toMatchObject({ name: dana.name });
});
