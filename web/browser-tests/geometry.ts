// Where things are on the page, for the browser tests that check a layout.
import type { Locator } from '@playwright/test';

import { expect } from './fixtures.js';

export interface Edges {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

export const rect = async (locator: Locator): Promise<Edges> => {
  const box = await locator.boundingBox();
  expect(box).not.toBeNull();
  const { x, y, width, height } = box!;
  return { left: x, right: x + width, top: y, bottom: y + height };
};

// The lowest bottom edge among everything the locator matches.
export const lowestBottom = async (locator: Locator) => {
  const boxes = await Promise.all((await locator.all()).map(rect));
  return Math.max(...boxes.map((box) => box.bottom));
};

// Places are compared to within a pixel.
export const expectSame = (actual: number, expected: number) =>
  expect(Math.abs(actual - expected)).toBeLessThanOrEqual(1);
export const expectNoMore = (actual: number, limit: number) => expect(actual).toBeLessThanOrEqual(limit + 1);
export const expectMore = (actual: number, limit: number) => expect(actual).toBeGreaterThan(limit + 1);

export const expectApart = (a: Edges, b: Edges) =>
  expect(a.right <= b.left + 1 || b.right <= a.left + 1 || a.bottom <= b.top + 1 || b.bottom <= a.top + 1).toBe(true);

// The expectations inside retry, as the layout may not have followed a change of size yet.
export const eventually = (check: () => Promise<void>) => expect(check).toPass({ timeout: 5_000 });
