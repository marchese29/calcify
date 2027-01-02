import styles from './Page.module.css';

export function OpeningPage({ message }: { message: string }) {
  return (
    <main className={styles.page}>
      <p role="status">{message}</p>
    </main>
  );
}
