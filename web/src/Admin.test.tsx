import { fireEvent, render, screen } from '@testing-library/react';
import { expect, test, vi } from 'vitest';

import { Admin } from './Admin';

test('says who is signed in, in one piece of text', () => {
  render(<Admin memberName="Teela" signOutStatus="ready" onSignOut={() => {}} />);

  expect(screen.getByText('Signed in as Teela')).toBeDefined();
});

test('offers to sign out, with nothing said of a failure', () => {
  const onSignOut = vi.fn();
  render(<Admin memberName="Teela" signOutStatus="ready" onSignOut={onSignOut} />);

  fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));

  expect(onSignOut).toHaveBeenCalledOnce();
  expect(screen.queryByRole('alert')).toBeNull();
});

test('cannot be pressed again while signing out', () => {
  render(<Admin memberName="Teela" signOutStatus="signing-out" onSignOut={() => {}} />);

  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Sign out' }).disabled).toBe(true);
  expect(screen.queryByRole('alert')).toBeNull();
});

test('says that signing out failed, with the button working again', () => {
  render(<Admin memberName="Teela" signOutStatus="failed" onSignOut={() => {}} />);

  expect(screen.getByRole('alert').textContent).toBe('Signing out failed. Try again.');
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Sign out' }).disabled).toBe(false);
});
