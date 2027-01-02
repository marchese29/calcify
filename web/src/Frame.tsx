import type { ReactNode } from 'react';
import { Navigate, NavLink, Route, Routes } from 'react-router';

import { Admin } from './Admin';
import { Dashboard } from './Dashboard';
import type { DashboardView } from './dashboardView';
import styles from './Frame.module.css';
import note from './Note.module.css';
import { type SignOutStatus, useSignOut } from './useSignOut';

/** What Frame has for its screens. */
interface ScreenProps {
  memberName: string;
  dashboard: DashboardView;
  onShowMore: () => void;
  signOutStatus: SignOutStatus;
  onSignOut: () => void;
}

interface ScreenEntry {
  path: string;
  label: string;
  heading: string;
  icon: ReactNode;
  content: (props: ScreenProps) => ReactNode;
}

function notThereYet() {
  return <p className={note.note}>This screen is not there yet.</p>;
}

/** The screens, in the nav's order. */
const screens: ScreenEntry[] = [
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
    content: ({ dashboard, onShowMore }) => <Dashboard view={dashboard} onShowMore={onShowMore} />,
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
    content: notThereYet,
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
    content: notThereYet,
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
    content: ({ memberName, signOutStatus, onSignOut }) => (
      <Admin memberName={memberName} signOutStatus={signOutStatus} onSignOut={onSignOut} />
    ),
  },
];

interface FrameProps {
  memberName: string;
  dashboard: DashboardView;
  onShowMore: () => void;
  signOut: () => Promise<void>;
  notice?: string;
}

/** The signed-in app: the screen of the address, over the nav, with any notice between them. */
export function Frame({ memberName, dashboard, onShowMore, signOut, notice }: FrameProps) {
  // Held here, so that leaving Admin and coming back forgets neither a sign-out under way nor one that failed.
  const { status, start } = useSignOut(signOut);

  return (
    <div className={styles.frame}>
      <Routes>
        {screens.map(({ path, heading, content }) => (
          <Route
            key={path}
            path={path}
            element={
              <Screen heading={heading}>
                {content({ memberName, dashboard, onShowMore, signOutStatus: status, onSignOut: start })}
              </Screen>
            }
          />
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

function Screen({ heading, children }: { heading: string; children: ReactNode }) {
  return (
    <>
      <header className={styles.bar}>
        <h1 className={styles.heading}>{heading}</h1>
      </header>
      <main className={styles.screen}>{children}</main>
    </>
  );
}
