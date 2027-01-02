import { afterEach, expect, test, vi } from 'vitest';

import { dayIn, daysBetween, nextDay, startOfDay } from './day';

afterEach(() => void vi.unstubAllEnvs());

test("reads the day in the household's timezone, not the browser's", () => {
  vi.stubEnv('TZ', 'Asia/Tokyo');
  // Between Tokyo's midnight and Los Angeles's.
  const moment = Date.parse('2027-01-12T20:00:00Z');

  expect(new Date(moment).getDate()).toBe(13);
  expect(dayIn(moment, 'America/Los_Angeles')).toBe('2027-01-12');
  expect(dayIn(moment, 'Pacific/Kiritimati')).toBe('2027-01-13');
});

test.each([
  ['2027-01-12', '2027-01-13'],
  ['2027-01-31', '2027-02-01'],
  ['2027-12-31', '2028-01-01'],
  ['2028-02-28', '2028-02-29'],
])('follows %s with %s', (day, next) => {
  expect(nextDay(day)).toBe(next);
});

test.each([
  ['2027-01-12', '2027-01-12', 0],
  ['2027-01-12', '2027-01-14', 2],
  ['2027-01-12', '2027-01-10', -2],
  ['2027-12-31', '2028-01-01', 1],
  // The clocks go forward in between.
  ['2027-03-13', '2027-03-15', 2],
])('counts the days from %s to %s', (from, to, days) => {
  expect(daysBetween(from, to)).toBe(days);
});

test.each([
  ['on an ordinary day', 'America/Los_Angeles', '2027-01-12', '2027-01-12T08:00:00Z'],
  ['on the day the clocks go forward', 'America/Los_Angeles', '2027-03-14', '2027-03-14T08:00:00Z'],
  ['on the day after that', 'America/Los_Angeles', '2027-03-15', '2027-03-15T07:00:00Z'],
  ['on the day the clocks go back', 'America/Los_Angeles', '2027-11-07', '2027-11-07T07:00:00Z'],
  ['on the day after that', 'America/Los_Angeles', '2027-11-08', '2027-11-08T08:00:00Z'],
  // Santiago goes from 24:00 on the 4th straight to 01:00 on the 5th.
  ['where midnight is skipped', 'America/Santiago', '2027-09-05', '2027-09-05T04:00:00Z'],
  // Havana goes from 01:00 back to 00:00.
  ['where midnight comes twice', 'America/Havana', '2027-11-07', '2027-11-07T04:00:00Z'],
  ['fourteen hours ahead of UTC', 'Pacific/Kiritimati', '2027-01-12', '2027-01-11T10:00:00Z'],
])('starts the day %s (%s, %s)', (_, timezone, day, start) => {
  expect(new Date(startOfDay(day, timezone)).toISOString()).toBe(new Date(start).toISOString());
});
