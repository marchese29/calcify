import { dan, expect, signIn, test } from './fixtures.js';

test('a member signs in and sees the app', async ({ page }) => {
  await signIn(page, dan);

  // The app's page needs no session, so ask who is signed in.
  const me = await page.request.get('/api/me');
  expect(await me.json()).toMatchObject({ name: dan.name });
});

test('a member comes back to the address they started from', async ({ page }) => {
  await page.goto('/admin');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.getByRole('button', { name: `Authorize as ${dan.sub}` }).click();

  await expect(page).toHaveURL('/admin');
});
