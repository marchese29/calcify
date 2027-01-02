import { useSyncExternalStore } from 'react';

import type { Today, TodayStore } from './today';

export function useToday(store: TodayStore): Today | undefined {
  return useSyncExternalStore(store.subscribe, store.getState);
}
