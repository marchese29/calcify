import { fireEvent, render, screen, within } from '@testing-library/react';
import { expect, test, vi } from 'vitest';

import { SortAndGroup, WhoseTabs } from './DashboardControls';

test('has a filter button named "Sort and group", which is disabled', () => {
  render(<SortAndGroup />);

  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Sort and group' }).disabled).toBe(true);
});

test('has the tabs Household and Mine, in that order, in a group named "Whose chores"', () => {
  render(<WhoseTabs whose="household" onChoose={() => {}} />);

  const tabs = within(screen.getByRole('group', { name: 'Whose chores' })).getAllByRole('button');

  expect(tabs.map((tab) => tab.textContent)).toEqual(['Household', 'Mine']);
});

test.each([
  ['household', 'Household', 'Mine'],
  ['mine', 'Mine', 'Household'],
] as const)('with %s chosen, has %s pressed and %s not', (whose, chosen, other) => {
  render(<WhoseTabs whose={whose} onChoose={() => {}} />);

  expect(screen.getByRole('button', { name: chosen }).getAttribute('aria-pressed')).toBe('true');
  expect(screen.getByRole('button', { name: other }).getAttribute('aria-pressed')).toBe('false');
});

test.each([
  ['household', 'Mine', 'mine'],
  ['mine', 'Household', 'household'],
] as const)('with %s chosen, asks for the other when %s is pressed', (whose, label, asked) => {
  const onChoose = vi.fn();
  render(<WhoseTabs whose={whose} onChoose={onChoose} />);

  fireEvent.click(screen.getByRole('button', { name: label }));

  expect(onChoose).toHaveBeenCalledExactlyOnceWith(asked);
});
