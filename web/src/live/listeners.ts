/** Calls every listener. What one throws is reported as an uncaught error, and stops neither the others nor the stream. */
export function tell<Args extends unknown[]>(all: Set<(...args: Args) => void>, ...args: Args) {
  for (const listener of all) {
    try {
      listener(...args);
    } catch (error) {
      reportError(error);
    }
  }
}
