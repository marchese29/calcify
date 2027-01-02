import { BrowserRouter } from 'react-router';

import { Frame } from './Frame';
import type { LiveStore } from './live/store';
import { useLiveState } from './live/useLiveState';
import { OpeningPage } from './OpeningPage';
import { SignedOutPage } from './SignedOutPage';
import { viewOf } from './view';

export function App({ store }: { store: LiveStore }) {
  const view = viewOf(useLiveState(store));
  switch (view.page) {
    case 'opening':
      return <OpeningPage message={view.message} />;
    case 'signed-out':
      return <SignedOutPage />;
    case 'app':
      // Only here is the address routed, so the signed-out page leaves it as it is.
      return (
        <BrowserRouter>
          <Frame memberName={view.memberName} signOut={store.signOut} notice={view.notice} />
        </BrowserRouter>
      );
  }
}
