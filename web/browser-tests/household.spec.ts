import { dan, expect, signIn, test } from './fixtures.js';

test('a seeded member sees a seeded task, two days late', async ({ page }) => {
  await signIn(page, dan);

  // The app shows no tasks yet, so the page reads the snapshot that opens the event stream.
  const daysFromToday = await page.evaluate(async (summary) => {
    const response = await fetch('/api/events');
    const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
    let text = '';
    while (!text.includes('\n\n')) text += (await reader.read()).value ?? '';
    await reader.cancel();
    const data = text.split('\n').find((line) => line.startsWith('data: '))!;
    const snapshot: { timezone: string; tasks: { summary: string; due: string }[] } = JSON.parse(data.slice(6));
    const task = snapshot.tasks.find((each) => each.summary === summary)!;
    // en-CA writes a date as YYYY-MM-DD.
    const today = new Date().toLocaleDateString('en-CA', { timeZone: snapshot.timezone });
    return (Date.parse(task.due) - Date.parse(today)) / 86_400_000;
  }, 'Water the plants');

  expect(daysFromToday).toBe(-2);
});
