import { fireEvent, render, screen, within } from '@testing-library/react';
import { expect, test, vi } from 'vitest';

import { Dashboard } from './Dashboard';
import type { Card, DashboardView, Group } from './dashboardView';

const card = (title: string): Card => ({ key: title, title, mark: 'To do' });

const todays = (...cards: Card[]): Group => ({ name: 'Today', heading: `Today · ${cards.length}`, cards });

const overdue: Group = { name: 'Overdue', heading: 'Overdue · 1', cards: [card('Water the plants')] };

const soon = (title: string, label: string): Card => ({
  key: title,
  title,
  mark: 'To do',
  due: { label, late: false },
});

const comingUp: Group = {
  name: 'Coming up',
  heading: 'Coming up · 5',
  cards: [soon('Beds', 'Tomorrow'), soon('Filter', 'In 2 days'), soon('Floors', 'In 4 days')],
  more: '+2 more',
};

const noDeadline: Group = { name: 'No deadline', heading: 'No deadline · 1', cards: [card('Fix the garden gate')] };

const groups = (...each: Group[]): DashboardView => ({ kind: 'groups', groups: each });

test.each([
  ['Loading…', { kind: 'loading' }],
  ['Nothing to do.', { kind: 'empty', text: 'Nothing to do.' }],
  ['Nothing of yours to do.', { kind: 'empty', text: 'Nothing of yours to do.' }],
] as const)('says only "%s" for that view', (text, view) => {
  const { container } = render(<Dashboard onShowMore={() => {}} view={view} />);

  expect(container.textContent).toBe(text);
});

test('shows each group under its heading, in order, as a list named by it', () => {
  render(<Dashboard onShowMore={() => {}} view={groups(overdue, todays(card('Dishes'), card('Laundry')))} />);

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

test('has a button under a cut group, before the next one, saying how many are left out', () => {
  const { container } = render(<Dashboard onShowMore={() => {}} view={groups(comingUp, noDeadline)} />);

  expect(screen.getByRole('button', { name: '+2 more' })).toBeDefined();
  expect(container.textContent).toBe(
    'Coming up · 5BedsTomorrowFilterIn 2 daysFloorsIn 4 days+2 moreNo deadline · 1Fix the garden gate',
  );
});

test('has no button under a group that is not cut', () => {
  render(<Dashboard onShowMore={() => {}} view={groups(overdue)} />);

  expect(screen.queryByRole('button')).toBeNull();
});

test('asks for the rest when the button is pressed', () => {
  const onShowMore = vi.fn();
  render(<Dashboard onShowMore={onShowMore} view={groups(comingUp)} />);

  fireEvent.click(screen.getByRole('button', { name: '+2 more' }));

  expect(onShowMore).toHaveBeenCalledOnce();
});

test('keeps the element of a card that changes, as others come in above it', () => {
  const dishes = card('Dishes');
  const { rerender } = render(<Dashboard onShowMore={() => {}} view={groups(todays(dishes))} />);
  const item = screen.getByRole('listitem');

  rerender(
    <Dashboard
      onShowMore={() => {}}
      view={groups(overdue, todays(card('Beds'), { ...dishes, title: 'Wash the dishes' }))}
    />,
  );

  const list = screen.getByRole('list', { name: 'Today · 2' });
  expect(within(list).getAllByRole('listitem')[1]).toBe(item);
  expect(item.textContent).toBe('Wash the dishes');
});
