import styles from './Admin.module.css';
import button from './Button.module.css';
import type { SignOutStatus } from './useSignOut';

interface AdminProps {
  memberName: string;
  signOutStatus: SignOutStatus;
  onSignOut: () => void;
}

export function Admin({ memberName, signOutStatus, onSignOut }: AdminProps) {
  return (
    <>
      <p className={styles.who}>{`Signed in as ${memberName}`}</p>
      <button className={button.button} disabled={signOutStatus === 'signing-out'} onClick={onSignOut}>
        Sign out
      </button>
      {signOutStatus === 'failed' && (
        <p className={styles.failure} role="alert">
          Signing out failed. Try again.
        </p>
      )}
    </>
  );
}
