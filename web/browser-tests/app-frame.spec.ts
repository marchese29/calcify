// The app's frame, sign-in and live data, walked as one member's visit on an iPhone.
import { dan, expect, signIn, test as base } from './fixtures.js';
import pinned from './today.json' with { type: 'json' };

const test = base.extend<{ renameTeela: (name: string) => Promise<void> }>({
  // Dan, the admin, signed in to a second browser session. Teardown gives Teela her name back, pass or fail.
  renameTeela: async ({ browser }, use) => {
    const context = await browser.newContext();
    const page = await context.newPage();
    await page.clock.setFixedTime(`${pinned.today}T12:00:00-08:00`);
    await signIn(page, dan);
    // A seeded member's id is the same as the `sub`.
    const rename = async (name: string) => {
      const response = await page.request.patch('/api/members/teela', { data: { name } });
      expect(response.ok()).toBe(true);
    };
    await use(rename);
    await rename('Teela');
    await context.close();
  },
});

test('a member signs in, moves around, sees a rename live, rides out a lost stream and signs out', async ({
  page,
  renameTeela,
}) => {
  const nav = page.getByRole('navigation', { name: 'Main' });
  const current = nav.locator('[aria-current="page"]');
  const heading = page.getByRole('heading', { level: 1 });
  const signInButton = page.getByRole('button', { name: 'Sign in' });
  const notice = page.getByText('No connection. Trying to reconnect…');
  const signedInAs = (name: string) => page.getByText(`Signed in as ${name}`, { exact: true });

  const expectSignedOut = async () => {
    await expect(heading).toHaveText('Calcify');
    await expect(signInButton).toBeVisible();
    await expect(nav).toHaveCount(0);
  };

  await page.goto('/');
  await expectSignedOut();

  // A callback for a sign-in that was never started.
  await page.goto('/auth/oidc/callback');
  await expect(heading).toHaveText('Signing in failed');

  await page.getByRole('link', { name: 'Try again' }).click();
  await page.getByRole('button', { name: 'Authorize as teela' }).click();
  await expect(nav.getByRole('link')).toHaveText(['Dashboard', 'All chores', 'New', 'Admin']);
  await expect(current).toHaveText('Dashboard');
  const box = (await nav.boundingBox())!;
  expect(box.y + box.height).toBeCloseTo(page.viewportSize()!.height);

  for (const screen of ['All chores', 'New', 'Admin']) {
    await nav.getByRole('link', { name: screen }).click();
    await expect(heading).toHaveText(screen);
    await expect(current).toHaveText(screen);
  }

  await page.reload();
  await expect(heading).toHaveText('Admin');
  await expect(current).toHaveText('Admin');
  await expect(signedInAs('Teela')).toBeVisible();

  await renameTeela('Teela M');
  await expect(signedInAs('Teela M')).toBeVisible();

  await page.route('**/api/events', (route) => route.abort());
  await page.reload();
  await expect(nav).toBeVisible();
  await expect(notice).toBeVisible();

  await renameTeela('Teela');
  await page.unroute('**/api/events');
  // The app's next retry can be 5 seconds off.
  await expect(notice).toBeHidden({ timeout: 15_000 });
  await expect(signedInAs('Teela')).toBeVisible();

  await page.getByRole('button', { name: 'Sign out' }).click();
  await expectSignedOut();
  await page.reload();
  await expectSignedOut();
});
