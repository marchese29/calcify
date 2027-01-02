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
