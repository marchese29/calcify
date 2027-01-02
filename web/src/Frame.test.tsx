import { fireEvent, render, screen, within } from '@testing-library/react';
import { BrowserRouter, MemoryRouter } from 'react-router';
import { expect, test } from 'vitest';

import { Frame } from './Frame';

test('has a nav named "Main" with the four screens in order, each at its own address', () => {
  render(
    <MemoryRouter>
      <Frame />
    </MemoryRouter>,
  );

  const links = within(screen.getByRole('navigation', { name: 'Main' })).getAllByRole('link');

  expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
    ['Dashboard', '/'],
    ['All chores', '/chores'],
    ['New', '/new'],
    ['Admin', '/admin'],
  ]);
});

test.each([
  { address: '/', heading: 'Chores', item: 'Dashboard' },
  { address: '/chores', heading: 'All chores', item: 'All chores' },
  { address: '/new', heading: 'New', item: 'New' },
  { address: '/admin', heading: 'Admin', item: 'Admin' },
])('shows the $heading screen at $address, with only $item current', ({ address, heading, item }) => {
  render(
    <MemoryRouter initialEntries={[address]}>
      <Frame />
    </MemoryRouter>,
  );

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(heading);
  expect(screen.getByRole('main').textContent).toBe('This screen is not there yet.');
  // Finding one by its being current fails if a second item is current too.
  expect(screen.getByRole('link', { current: 'page' }).textContent).toBe(item);
});

test('shows the screen of the item pressed, and makes that item current', () => {
  render(
    <MemoryRouter>
      <Frame />
    </MemoryRouter>,
  );

  fireEvent.click(screen.getByRole('link', { name: 'All chores' }));

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('All chores');
  expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('All chores');
});

test('announces a notice that comes and goes in a status that is there all along', () => {
  const { rerender } = render(
    <MemoryRouter>
      <Frame />
    </MemoryRouter>,
  );
  // A screen reader announces a change inside a status it already knows, so it has to be the same one afterwards.
  const status = screen.getByRole('status');

  rerender(
    <MemoryRouter>
      <Frame notice="No connection. Trying to reconnect…" />
    </MemoryRouter>,
  );

  expect(status.textContent).toBe('No connection. Trying to reconnect…');

  rerender(
    <MemoryRouter>
      <Frame />
    </MemoryRouter>,
  );

  expect(status.textContent).toBe('');
});

test('shows the Dashboard at "/" for an unknown address, which it takes out of the history', () => {
  window.history.replaceState(null, '', '/nowhere');
  const entries = window.history.length;

  render(
    <BrowserRouter>
      <Frame />
    </BrowserRouter>,
  );

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Chores');
  expect(window.location.pathname).toBe('/');
  // A new entry would send Back to the unknown address, and so straight here again.
  expect(window.history.length).toBe(entries);
});
