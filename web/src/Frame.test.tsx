import { fireEvent, render, screen, within } from '@testing-library/react';
import { BrowserRouter, MemoryRouter } from 'react-router';
import { expect, test, vi } from 'vitest';

import { Frame } from './Frame';

test('has a nav named "Main" with the four screens in order, each at its own address', () => {
  render(
    <MemoryRouter>
      <Frame memberName="Teela" signOut={async () => {}} />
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
])('shows the $heading screen at $address, with only $item current', ({ address, heading, item }) => {
  render(
    <MemoryRouter initialEntries={[address]}>
      <Frame memberName="Teela" signOut={async () => {}} />
    </MemoryRouter>,
  );

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(heading);
  expect(screen.getByRole('main').textContent).toBe('This screen is not there yet.');
  // Finding one by its being current fails if a second item is current too.
  expect(screen.getByRole('link', { current: 'page' }).textContent).toBe(item);
});

test('shows the Admin screen at /admin, with who is signed in and only Admin current', () => {
  render(
    <MemoryRouter initialEntries={['/admin']}>
      <Frame memberName="Teela" signOut={async () => {}} />
    </MemoryRouter>,
  );

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Admin');
  expect(screen.getByText('Signed in as Teela')).toBeDefined();
  expect(screen.queryByText('This screen is not there yet.')).toBeNull();
  expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('Admin');
});

test('remembers a sign-out under way after leaving Admin and coming back', () => {
  const signOut = vi.fn(() => new Promise<void>(() => {}));
  render(
    <MemoryRouter initialEntries={['/admin']}>
      <Frame memberName="Teela" signOut={signOut} />
    </MemoryRouter>,
  );
  fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));

  fireEvent.click(screen.getByRole('link', { name: 'Dashboard' }));
  fireEvent.click(screen.getByRole('link', { name: 'Admin' }));

  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Sign out' }).disabled).toBe(true);
  expect(signOut).toHaveBeenCalledOnce();
});

test('shows the screen of the item pressed, and makes that item current', () => {
  render(
    <MemoryRouter>
      <Frame memberName="Teela" signOut={async () => {}} />
    </MemoryRouter>,
  );

  fireEvent.click(screen.getByRole('link', { name: 'All chores' }));

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('All chores');
  expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('All chores');
});

test('announces a notice that comes and goes in a status that is there all along', () => {
  const { rerender } = render(
    <MemoryRouter>
      <Frame memberName="Teela" signOut={async () => {}} />
    </MemoryRouter>,
  );
  // A screen reader announces a change inside a status it already knows, so it has to be the same one afterwards.
  const status = screen.getByRole('status');

  rerender(
    <MemoryRouter>
      <Frame memberName="Teela" signOut={async () => {}} notice="No connection. Trying to reconnect…" />
    </MemoryRouter>,
  );

  expect(status.textContent).toBe('No connection. Trying to reconnect…');

  rerender(
    <MemoryRouter>
      <Frame memberName="Teela" signOut={async () => {}} />
    </MemoryRouter>,
  );

  expect(status.textContent).toBe('');
});

test('shows the Dashboard at "/" for an unknown address, which it takes out of the history', () => {
  window.history.replaceState(null, '', '/nowhere');
  const entries = window.history.length;

  render(
    <BrowserRouter>
      <Frame memberName="Teela" signOut={async () => {}} />
    </BrowserRouter>,
  );

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Chores');
  expect(window.location.pathname).toBe('/');
  // A new entry would send Back to the unknown address, and so straight here again.
  expect(window.history.length).toBe(entries);
});
