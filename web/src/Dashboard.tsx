import { useId } from 'react';

import styles from './Dashboard.module.css';
import type { DashboardView, Group } from './dashboardView';
import note from './Note.module.css';
import { TaskCard } from './TaskCard';

export function Dashboard({ view }: { view: DashboardView }) {
  switch (view.kind) {
    case 'loading':
      return <p className={note.note}>Loading…</p>;
    case 'empty':
      return <p className={note.note}>Nothing to do.</p>;
    case 'groups':
      return (
        <div className={styles.groups}>
          {view.groups.map((group) => (
            <TaskGroup key={group.name} group={group} />
          ))}
        </div>
      );
  }
}

function TaskGroup({ group: { heading, cards } }: { group: Group }) {
  const id = useId();
  return (
    <section className={styles.group}>
      <h2 id={id} className={styles.heading}>
        {heading}
      </h2>
      {/* The role is said, as Safari drops it from a list with no bullets. */}
      <ul role="list" className={styles.cards} aria-labelledby={id}>
        {cards.map((card) => (
          <TaskCard key={card.key} card={card} />
        ))}
      </ul>
    </section>
  );
}
