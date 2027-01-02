import { render, screen } from '@testing-library/react';
import { expect, test } from 'vitest';

import type { Card } from './dashboardView';
import { TaskCard } from './TaskCard';

const card: Card = { key: 'dishes', title: 'Do the dishes', mark: 'To do' };

test.each(['To do', 'In progress', 'Blocked'] as const)('names the mark "%s"', (mark) => {
  render(<TaskCard card={{ ...card, mark }} />);

  expect(screen.getByRole('img', { name: mark })).toBeDefined();
});

test('shows only the title, with an empty circle named "Unassigned", when there is nothing else to say', () => {
  render(<TaskCard card={card} />);

  expect(screen.getByRole('listitem').textContent).toBe('Do the dishes');
  expect(screen.getByRole('img', { name: 'Unassigned' }).textContent).toBe('');
});

test('shows what the task needs under its title', () => {
  render(<TaskCard card={{ ...card, mark: 'Blocked', needs: 'Needs: Soap' }} />);

  expect(screen.getByText('Needs: Soap')).toBeDefined();
});

test.each([
  { label: '2d late', late: true },
  { label: 'Tomorrow', late: false },
])('shows the due label "$label"', (due) => {
  render(<TaskCard card={{ ...card, due }} />);

  expect(screen.getByText(due.label)).toBeDefined();
});

test.each([
  { name: 'Dan', initial: 'D', own: true },
  { name: 'Teela', initial: 'T', own: false },
])('shows the initial of $name in a circle that names them', (assignee) => {
  render(<TaskCard card={{ ...card, assignee }} />);

  expect(screen.getByRole('img', { name: `Assigned to ${assignee.name}` }).textContent).toBe(assignee.initial);
  expect(screen.queryByRole('img', { name: 'Unassigned' })).toBeNull();
});
