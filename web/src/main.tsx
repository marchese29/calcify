import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import '@fontsource/inter/400.css';
import '@fontsource/inter/600.css';
import '@fontsource/inter/700.css';

import './tokens.css';
import './base.css';
import { App } from './App';
import { startLiveStore } from './live/store';
import { startTodayStore } from './live/today';

// Outside React, so that strict mode does not open a second stream.
const store = startLiveStore();
// Now, to hear the first snapshot.
const todayStore = startTodayStore(store);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App store={store} todayStore={todayStore} />
  </StrictMode>,
);
