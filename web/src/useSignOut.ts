import { useState } from 'react';

export type SignOutStatus = 'ready' | 'signing-out' | 'failed';

/** Signing out as a button sees it. A success has no status: it takes the whole app off the screen. */
export function useSignOut(signOut: () => Promise<void>): { status: SignOutStatus; start: () => void } {
  const [status, setStatus] = useState<SignOutStatus>('ready');
  const start = () => {
    setStatus('signing-out');
    signOut().catch(() => setStatus('failed'));
  };
  return { status, start };
}
