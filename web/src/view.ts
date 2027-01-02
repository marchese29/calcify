import type { LiveState } from './live/store';

/** What the whole window shows. */
export type View =
  { page: 'opening'; message: string } | { page: 'signed-out' } | { page: 'app'; memberName: string; notice?: string };

const CONNECTION_LOST = 'No connection. Trying to reconnect…';

export function viewOf(state: LiveState): View {
  switch (state.status) {
    case 'starting':
      return { page: 'opening', message: state.lost ? CONNECTION_LOST : 'Loading…' };
    case 'signed-out':
      return { page: 'signed-out' };
    case 'signed-in': {
      // The household's members follow a rename; `me` is as old as the last connection.
      const member = state.household?.members.find(({ id }) => id === state.me.id);
      return {
        page: 'app',
        memberName: (member ?? state.me).name,
        notice: state.lost ? CONNECTION_LOST : undefined,
      };
    }
  }
}
