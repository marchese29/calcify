import type { LiveState } from './live/store';

/** What the whole window shows. */
export type View = { page: 'opening'; message: string } | { page: 'signed-out' } | { page: 'app' };

export function viewOf(state: LiveState): View {
  switch (state.status) {
    case 'starting':
      return { page: 'opening', message: state.lost ? 'No connection. Trying to reconnect…' : 'Loading…' };
    case 'signed-out':
      return { page: 'signed-out' };
    case 'signed-in':
      return { page: 'app' };
  }
}
