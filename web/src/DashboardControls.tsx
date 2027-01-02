// What the Dashboard has in the top bar: the filter button beside the heading and the tabs under it.

import styles from './DashboardControls.module.css';
import type { Whose } from './dashboardView';

/** Drawn where it will be, and disabled until it does something. */
export function SortAndGroup() {
  return (
    <button type="button" className={styles.filter} aria-label="Sort and group" disabled>
      <svg className={styles.icon} viewBox="0 0 20 20" aria-hidden="true">
        <path d="M3 5h14M5 10h10M8 15h4" />
      </svg>
    </button>
  );
}

const tabs: { whose: Whose; label: string }[] = [
  { whose: 'household', label: 'Household' },
  { whose: 'mine', label: 'Mine' },
];

export function WhoseTabs({ whose, onChoose }: { whose: Whose; onChoose: (whose: Whose) => void }) {
  return (
    <div className={styles.tabs} role="group" aria-label="Whose chores">
      {tabs.map((tab) => (
        <button
          key={tab.whose}
          type="button"
          className={styles.tab}
          aria-pressed={tab.whose === whose}
          onClick={() => onChoose(tab.whose)}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}
