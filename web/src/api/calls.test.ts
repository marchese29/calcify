import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { getFinishedTasks, getMe, logout, onSignedOut, openStream, RequestError, SignedOutError } from './calls';

const fetchStandIn = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal('fetch', fetchStandIn);
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchStandIn.mockReset();
});

const signal = new AbortController().signal;

const calls = [
  ['getMe', () => getMe(signal)],
  ['logout', () => logout()],
  ['getFinishedTasks', () => getFinishedTasks('2027-01-12T00:00:00-08:00')],
  ['openStream', () => openStream(signal)],
] as const;

test('asks who is signed in', async () => {
  const me = { id: 'dan', name: 'Dan', admin: true };
  fetchStandIn.mockResolvedValue(Response.json(me));

  expect(await getMe(signal)).toEqual(me);
  expect(fetchStandIn).toHaveBeenCalledWith('/api/me', { signal });
});

test('logs out with a POST', async () => {
  fetchStandIn.mockResolvedValue(new Response(null, { status: 204 }));

  await logout();

  expect(fetchStandIn).toHaveBeenCalledWith('/auth/logout', { method: 'POST' });
});

test.each(['2027-01-12T00:00:00+01:00', '2027-01-12T00:00:00-08:00'])(
  'asks for the tasks finished since %s',
  async (since) => {
    fetchStandIn.mockResolvedValue(Response.json([{ uid: 'feed-cat' }]));

    expect(await getFinishedTasks(since)).toEqual([{ uid: 'feed-cat' }]);

    const url = new URL(fetchStandIn.mock.calls[0][0] as string, 'http://calcify.test');
    expect(url.pathname).toBe('/api/tasks/finished');
    expect(url.searchParams.get('since')).toBe(since);
  },
);

test('opens the stream and gives its response', async () => {
  const response = new Response('');
  fetchStandIn.mockResolvedValue(response);

  expect(await openStream(signal)).toBe(response);
  expect(fetchStandIn).toHaveBeenCalledWith('/api/events', { signal });
});

test.each(calls)('%s says a 401 is being signed out', async (_, call) => {
  fetchStandIn.mockResolvedValue(new Response(null, { status: 401 }));

  await expect(call()).rejects.toThrow(SignedOutError);
});

test('tells its listener of a 401 and of nothing else, until stopped', async () => {
  const listener = vi.fn();
  const stop = onSignedOut(listener);

  fetchStandIn.mockResolvedValueOnce(new Response(null, { status: 503 }));
  await expect(logout()).rejects.toThrow(RequestError);
  expect(listener).not.toHaveBeenCalled();

  fetchStandIn.mockResolvedValue(new Response(null, { status: 401 }));
  await expect(logout()).rejects.toThrow(SignedOutError);
  stop();
  await expect(logout()).rejects.toThrow(SignedOutError);

  expect(listener).toHaveBeenCalledTimes(1);
});

test.each(calls)('%s fails on any other status', async (_, call) => {
  fetchStandIn.mockResolvedValue(new Response(null, { status: 503 }));

  await expect(call()).rejects.toThrow(RequestError);
});

test.each(calls)('%s fails when the request cannot be sent', async (_, call) => {
  fetchStandIn.mockRejectedValue(new TypeError('Failed to fetch'));

  await expect(call()).rejects.toThrow(RequestError);
});

test('fails on an answer that is not JSON', async () => {
  fetchStandIn.mockResolvedValue(new Response('<!doctype html>'));

  await expect(getMe(signal)).rejects.toThrow(RequestError);
});
