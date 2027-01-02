import { act, renderHook } from '@testing-library/react';
import { expect, test, vi } from 'vitest';

import { useSignOut } from './useSignOut';

test('is ready, and has not signed out, until it is started', () => {
  const signOut = vi.fn(async () => {});

  const { result } = renderHook(() => useSignOut(signOut));

  expect(result.current.status).toBe('ready');
  expect(signOut).not.toHaveBeenCalled();
});

test('is signing out while the sign-out is under way', () => {
  const signOut = vi.fn(() => new Promise<void>(() => {}));
  const { result } = renderHook(() => useSignOut(signOut));

  act(() => result.current.start());

  expect(result.current.status).toBe('signing-out');
  expect(signOut).toHaveBeenCalledOnce();
});

test('stays signing out after a success, until the app leaves the screen', async () => {
  const { result } = renderHook(() => useSignOut(async () => {}));

  await act(async () => result.current.start());

  expect(result.current.status).toBe('signing-out');
});

test('has failed when the sign-out does', async () => {
  const signOut = async () => {
    throw new TypeError('Failed to fetch');
  };
  const { result } = renderHook(() => useSignOut(signOut));

  await act(async () => result.current.start());

  expect(result.current.status).toBe('failed');
});

test('signs out again when started after a failure', async () => {
  const signOut = vi.fn(() => new Promise<void>(() => {})).mockRejectedValueOnce(new TypeError('Failed to fetch'));
  const { result } = renderHook(() => useSignOut(signOut));
  await act(async () => result.current.start());

  act(() => result.current.start());

  expect(result.current.status).toBe('signing-out');
  expect(signOut).toHaveBeenCalledTimes(2);
});
