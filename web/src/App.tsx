import { useState } from 'react';
import { BrowserRouter } from 'react-router';

import type { Whose } from './dashboardView';
import { Frame } from './Frame';
import type { LiveStore } from './live/store';
import type { TodayStore } from './live/today';
import { useLiveState } from './live/useLiveState';
import { useToday } from './live/useToday';
import { OpeningPage } from './OpeningPage';
import { SignedOutPage } from './SignedOutPage';
import { viewOf } from './view';

export function App({ store, todayStore }: { store: LiveStore; todayStore: TodayStore }) {
  // Held above the screens, so that only a reload cuts Coming up again or goes back to Household.
  const [comingUpOpen, setComingUpOpen] = useState(false);
  const [whose, setWhose] = useState<Whose>('household');
  const view = viewOf(useLiveState(store), useToday(todayStore), comingUpOpen, whose);
  switch (view.page) {
    case 'opening':
      return <OpeningPage message={view.message} />;
    case 'signed-out':
      return <SignedOutPage />;
    case 'app':
      // Only here is the address routed, so the signed-out page leaves it as it is.
      return (
        <BrowserRouter>
          <Frame
            memberName={view.memberName}
            dashboard={view.dashboard}
            onShowMore={() => setComingUpOpen(true)}
            whose={whose}
            onChooseWhose={setWhose}
            signOut={store.signOut}
            notice={view.notice}
          />
        </BrowserRouter>
      );
  }
}
