import { fireEvent, render, screen } from '@testing-library/react';
import { expect, test, vi } from 'vitest';

import { SignedOutPage } from './SignedOutPage';

test('sends the browser to the server to sign in when "Sign in" is pressed', () => {
  // jsdom cannot leave the page, so the submission is caught on its way out.
  const submitted = vi.fn((event: Event) => event.preventDefault());
  document.addEventListener('submit', submitted, { once: true });
  render(<SignedOutPage />);

  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));

  expect(submitted).toHaveBeenCalledOnce();
  const form = submitted.mock.calls[0][0].target as HTMLFormElement;
  expect(new URL(form.action).pathname).toBe('/auth/login');
  expect(form.method).toBe('get');
});

test('sends the path the member is on, to come back to', () => {
  window.history.replaceState(null, '', '/admin');
  render(<SignedOutPage />);

  const form = screen.getByRole('button', { name: 'Sign in' }).closest('form')!;

  expect(Object.fromEntries(new FormData(form))).toEqual({ return_to: '/admin' });
});
