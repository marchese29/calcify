import { fireEvent, render, screen, within } from '@testing-library/react';
import { BrowserRouter, MemoryRouter } from 'react-router';
import { expect, test, vi } from 'vitest';

import type { DashboardView } from './dashboardView';
import { Frame } from './Frame';

const loading: DashboardView = { kind: 'loading' };

test('has a nav named "Main" with the four screens in order, each at its own address', () => {
  render(
    <MemoryRouter>
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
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

test('labels each nav link itself, so its name does not rest on the printed label the rail leaves out', () => {
  render(
    <MemoryRouter>
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
    </MemoryRouter>,
  );

  const nav = within(screen.getByRole('navigation', { name: 'Main' }));

  // By label and not by role and name, which the printed label alone would satisfy here, where no styles apply.
  expect(nav.getByLabelText('Dashboard').getAttribute('href')).toBe('/');
  expect(nav.getByLabelText('All chores').getAttribute('href')).toBe('/chores');
  expect(nav.getByLabelText('New').getAttribute('href')).toBe('/new');
  expect(nav.getByLabelText('Admin').getAttribute('href')).toBe('/admin');
});

test('shows the Dashboard it is handed at /, under "Chores", with only Dashboard current', () => {
  render(
    <MemoryRouter>
      <Frame
        memberName="Teela"
        dashboard={{ kind: 'empty', text: 'Nothing to do.' }}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
    </MemoryRouter>,
  );

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Chores');
  expect(screen.getByRole('main').textContent).toBe('Nothing to do.');
  expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('Dashboard');
});

test("hands on a press of the Dashboard's button for the rest of a group", () => {
  const onShowMore = vi.fn();
  const cut: DashboardView = {
    kind: 'groups',
    groups: [
      {
        name: 'Coming up',
        heading: 'Coming up · 4',
        cards: [
          { key: 'Beds', title: 'Beds', mark: 'To do', due: { label: 'Tomorrow', late: false } },
          { key: 'Filter', title: 'Filter', mark: 'To do', due: { label: 'In 2 days', late: false } },
          { key: 'Floors', title: 'Floors', mark: 'To do', due: { label: 'In 3 days', late: false } },
        ],
        more: '+1 more',
      },
    ],
  };
  render(
    <MemoryRouter>
      <Frame
        memberName="Teela"
        dashboard={cut}
        onShowMore={onShowMore}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
    </MemoryRouter>,
  );

  fireEvent.click(screen.getByRole('button', { name: '+1 more' }));

  expect(onShowMore).toHaveBeenCalledOnce();
});

test("has the Dashboard's filter button and tabs on it, with the tab it is handed chosen", () => {
  render(
    <MemoryRouter>
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="mine"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
    </MemoryRouter>,
  );

  expect(screen.getByRole('button', { name: 'Sort and group' })).toBeDefined();
  expect(screen.getByRole('group', { name: 'Whose chores' })).toBeDefined();
  expect(screen.getByRole('button', { pressed: true }).textContent).toBe('Mine');
});

test('hands on a press of a tab', () => {
  const onChooseWhose = vi.fn();
  render(
    <MemoryRouter>
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={onChooseWhose}
        signOut={async () => {}}
      />
    </MemoryRouter>,
  );

  fireEvent.click(screen.getByRole('button', { name: 'Mine' }));

  expect(onChooseWhose).toHaveBeenCalledExactlyOnceWith('mine');
});

test.each(['/chores', '/new', '/admin'])('has neither the filter button nor the tabs at %s', (address) => {
  render(
    <MemoryRouter initialEntries={[address]}>
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
    </MemoryRouter>,
  );

  expect(screen.queryByRole('button', { name: 'Sort and group' })).toBeNull();
  expect(screen.queryByRole('group', { name: 'Whose chores' })).toBeNull();
});

test.each([
  { address: '/chores', heading: 'All chores', item: 'All chores' },
  { address: '/new', heading: 'New', item: 'New' },
])('shows the $heading screen at $address, with only $item current', ({ address, heading, item }) => {
  render(
    <MemoryRouter initialEntries={[address]}>
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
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
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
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
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={signOut}
      />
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
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
    </MemoryRouter>,
  );

  fireEvent.click(screen.getByRole('link', { name: 'All chores' }));

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('All chores');
  expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('All chores');
});

test('announces a notice that comes and goes in a status that is there all along', () => {
  const { rerender } = render(
    <MemoryRouter>
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
    </MemoryRouter>,
  );
  // A screen reader announces a change inside a status it already knows, so it has to be the same one afterwards.
  const status = screen.getByRole('status');

  rerender(
    <MemoryRouter>
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
        notice="No connection. Trying to reconnect…"
      />
    </MemoryRouter>,
  );

  expect(status.textContent).toBe('No connection. Trying to reconnect…');

  rerender(
    <MemoryRouter>
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
    </MemoryRouter>,
  );

  expect(status.textContent).toBe('');
});

test('shows the Dashboard at "/" for an unknown address, which it takes out of the history', () => {
  window.history.replaceState(null, '', '/nowhere');
  const entries = window.history.length;

  render(
    <BrowserRouter>
      <Frame
        memberName="Teela"
        dashboard={loading}
        onShowMore={() => {}}
        whose="household"
        onChooseWhose={() => {}}
        signOut={async () => {}}
      />
    </BrowserRouter>,
  );

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Chores');
  expect(window.location.pathname).toBe('/');
  // A new entry would send Back to the unknown address, and so straight here again.
  expect(window.history.length).toBe(entries);
});
