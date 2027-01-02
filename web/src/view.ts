import type { LiveState } from './live/store';

/** What the whole window shows. */
export type View = { page: 'opening'; message: string } | { page: 'signed-out' } | { page: 'app'; notice?: string };

const CONNECTION_LOST = 'No connection. Trying to reconnect…';

export function viewOf(state: LiveState): View {
  switch (state.status) {
    case 'starting':
      return { page: 'opening', message: state.lost ? CONNECTION_LOST : 'Loading…' };
    case 'signed-out':
      return { page: 'signed-out' };
    case 'signed-in':
      return { page: 'app', notice: state.lost ? CONNECTION_LOST : undefined };
  }
}
