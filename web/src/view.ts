import { dashboardOf, type DashboardView, type Whose } from './dashboardView';
import type { LiveState } from './live/store';
import type { Today } from './live/today';

/** What the whole window shows. */
export type View =
  | { page: 'opening'; message: string }
  | { page: 'signed-out' }
  | { page: 'app'; memberName: string; dashboard: DashboardView; notice?: string };

const CONNECTION_LOST = 'No connection. Trying to reconnect…';

export function viewOf(state: LiveState, today: Today | undefined, comingUpOpen: boolean, whose: Whose): View {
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
        dashboard: dashboardOf(state.household, today, state.me.id, comingUpOpen, whose),
        notice: state.lost ? CONNECTION_LOST : undefined,
      };
    }
  }
}
