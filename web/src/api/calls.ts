import type { FinishedTask, Me } from './types';

/** The server answered 401. */
export class SignedOutError extends Error {}

/** Any other failure of a call. */
export class RequestError extends Error {}

const signedOutListeners = new Set<() => void>();

/** Tells `listener` of every call answered with a 401, before that call fails. Returns what stops it. */
export function onSignedOut(listener: () => void): () => void {
  signedOutListeners.add(listener);
  return () => void signedOutListeners.delete(listener);
}

async function request(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch (cause) {
    throw new RequestError(`${path} could not be sent`, { cause });
  }
  if (response.status === 401) {
    for (const listener of signedOutListeners) listener();
    throw new SignedOutError(`${path} answered 401`);
  }
  if (!response.ok) throw new RequestError(`${path} answered ${response.status}`);
  return response;
}

// Client and server ship together, so an answer's shape is not checked.
async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await request(path, { signal });
  try {
    return (await response.json()) as T;
  } catch (cause) {
    throw new RequestError(`${path} gave no readable answer`, { cause });
  }
}

export function getMe(signal: AbortSignal): Promise<Me> {
  return getJson('/api/me', signal);
}

export async function logout(): Promise<void> {
  await request('/auth/logout', { method: 'POST' });
}

export function getFinishedTasks(since: string): Promise<FinishedTask[]> {
  return getJson(`/api/tasks/finished?${new URLSearchParams({ since })}`);
}

/** The response of the event stream, for `readEvents`. */
export function openStream(signal: AbortSignal): Promise<Response> {
  return request('/api/events', { signal });
}
