import { Navigate, NavLink, Route, Routes } from 'react-router';

import styles from './Frame.module.css';

/** The screens, in the nav's order. */
const screens = [
  {
    path: '/',
    label: 'Dashboard',
    heading: 'Chores',
    icon: (
      <>
        <rect x="3" y="3" width="7" height="7" rx="1.5" />
        <rect x="14" y="3" width="7" height="7" rx="1.5" />
        <rect x="3" y="14" width="7" height="7" rx="1.5" />
        <rect x="14" y="14" width="7" height="7" rx="1.5" />
      </>
    ),
  },
  {
    path: '/chores',
    label: 'All chores',
    heading: 'All chores',
    icon: (
      <>
        <path d="M8 6h13M8 12h13M8 18h13" />
        <circle cx="4" cy="6" r="1" />
        <circle cx="4" cy="12" r="1" />
        <circle cx="4" cy="18" r="1" />
      </>
    ),
  },
  {
    path: '/new',
    label: 'New',
    heading: 'New',
    icon: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="M12 8v8M8 12h8" />
      </>
    ),
  },
  {
    path: '/admin',
    label: 'Admin',
    heading: 'Admin',
    icon: (
      <>
        <path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0" />
        <circle cx="16" cy="6" r="2" />
        <circle cx="10" cy="12" r="2" />
        <circle cx="18" cy="18" r="2" />
      </>
    ),
  },
];

/** The signed-in app: the screen of the address, over the nav, with any notice between them. */
export function Frame({ notice }: { notice?: string }) {
  return (
    <div className={styles.frame}>
      <Routes>
        {screens.map(({ path, heading }) => (
          <Route key={path} path={path} element={<Placeholder heading={heading} />} />
        ))}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      {/* The live region is always there, as a screen reader may not announce one that arrives with its text. */}
      <div role="status">{notice && <p className={styles.notice}>{notice}</p>}</div>
      <nav className={styles.nav} aria-label="Main">
        {screens.map(({ path, label, icon }) => (
          // NavLink marks the current one with aria-current="page", which the styles go by.
          <NavLink key={path} to={path} className={styles.item}>
            <svg className={styles.icon} viewBox="0 0 24 24" aria-hidden="true">
              {icon}
            </svg>
            <span>{label}</span>
          </NavLink>
        ))}
      </nav>
    </div>
  );
}

function Placeholder({ heading }: { heading: string }) {
  return (
    <>
      <header className={styles.bar}>
        <h1 className={styles.heading}>{heading}</h1>
      </header>
      <main className={styles.screen}>
        <p className={styles.note}>This screen is not there yet.</p>
      </main>
    </>
  );
}
