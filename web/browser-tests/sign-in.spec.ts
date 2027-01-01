import { dan, expect, signIn, test } from './fixtures.js';

test('a member signs in and sees the app', async ({ page }) => {
  await signIn(page, dan);

  // The app's page needs no session, so ask who is signed in.
  const me = await page.request.get('/api/me');
  expect(await me.json()).toMatchObject({ name: dan.name });
});
