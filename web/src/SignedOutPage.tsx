import button from './Button.module.css';
import styles from './Page.module.css';

export function SignedOutPage() {
  return (
    <main className={styles.page}>
      <h1 className={styles.title}>Calcify</h1>
      {/* The server starts the sign-in, so the browser has to leave the app for it. */}
      <form action="/auth/login">
        <input type="hidden" name="return_to" value={window.location.pathname} />
        <button className={button.button}>Sign in</button>
      </form>
    </main>
  );
}
