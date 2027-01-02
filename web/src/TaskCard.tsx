import type { ReactNode } from 'react';

import type { Card } from './dashboardView';
import styles from './TaskCard.module.css';

const MARKS: Record<Card['mark'], ReactNode> = {
  'To do': <circle className={styles.ring} cx="12" cy="12" r="9" />,
  'In progress': (
    <>
      <circle className={styles.ring} cx="12" cy="12" r="9" />
      <path d="M12 3 A9 9 0 0 1 12 21 Z" />
    </>
  ),
  Blocked: (
    <>
      <circle className={styles.ring} cx="12" cy="12" r="9" strokeDasharray="3 3" />
      <rect x="9" y="8" width="2" height="8" />
      <rect x="13" y="8" width="2" height="8" />
    </>
  ),
};

export function TaskCard({ card: { title, mark, needs, due, assignee } }: { card: Card }) {
  return (
    <li className={styles.card}>
      <svg className={styles.mark} viewBox="0 0 24 24" role="img" aria-label={mark}>
        {MARKS[mark]}
      </svg>
      <div className={styles.text}>
        <span className={styles.title}>{title}</span>
        {needs && <span className={styles.needs}>{needs}</span>}
      </div>
      {due && <span className={due.late ? styles.late : styles.due}>{due.label}</span>}
      <span className={styles.who} role="img" aria-label={assignee ? `Assigned to ${assignee.name}` : 'Unassigned'}>
        {assignee ? (
          <span className={assignee.own ? styles.own : styles.other}>{assignee.initial}</span>
        ) : (
          <span className={styles.nobody} />
        )}
      </span>
    </li>
  );
}
