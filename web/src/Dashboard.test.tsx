import { render, screen, within } from '@testing-library/react';
import { expect, test } from 'vitest';

import { Dashboard } from './Dashboard';
import type { Card, DashboardView, Group } from './dashboardView';

const card = (title: string): Card => ({ key: title, title, mark: 'To do' });

const todays = (...cards: Card[]): Group => ({ name: 'Today', heading: `Today · ${cards.length}`, cards });

const overdue: Group = { name: 'Overdue', heading: 'Overdue · 1', cards: [card('Water the plants')] };

const groups = (...each: Group[]): DashboardView => ({ kind: 'groups', groups: each });

test.each([
  ['loading', 'Loading…'],
  ['empty', 'Nothing to do.'],
] as const)('says only "%s" as "%s"', (kind, text) => {
  const { container } = render(<Dashboard view={{ kind }} />);

  expect(container.textContent).toBe(text);
});

test('shows each group under its heading, in order, as a list named by it', () => {
  render(<Dashboard view={groups(overdue, todays(card('Dishes'), card('Laundry')))} />);

  expect(screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent)).toEqual([
    'Overdue · 1',
    'Today · 2',
  ]);
  const list = screen.getByRole('list', { name: 'Today · 2' });
  expect(
    within(list)
      .getAllByRole('listitem')
      .map((item) => item.textContent),
  ).toEqual(['Dishes', 'Laundry']);
});

test('keeps the element of a card that changes, as others come in above it', () => {
  const dishes = card('Dishes');
  const { rerender } = render(<Dashboard view={groups(todays(dishes))} />);
  const item = screen.getByRole('listitem');

  rerender(<Dashboard view={groups(overdue, todays(card('Beds'), { ...dishes, title: 'Wash the dishes' }))} />);

  const list = screen.getByRole('list', { name: 'Today · 2' });
  expect(within(list).getAllByRole('listitem')[1]).toBe(item);
  expect(item.textContent).toBe('Wash the dishes');
});
