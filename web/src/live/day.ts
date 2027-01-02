// The household's days, as YYYY-MM-DD, whatever the browser's own timezone is. Moments are in epoch milliseconds.

const DAY_MS = 24 * 60 * 60 * 1000;

function dayReader(timezone: string): (moment: number) => string {
  const format = new Intl.DateTimeFormat('en-US', {
    timeZone: timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  });
  return (moment) => {
    const parts = Object.fromEntries(format.formatToParts(moment).map(({ type, value }) => [type, value]));
    return `${parts.year}-${parts.month}-${parts.day}`;
  };
}

export function dayIn(moment: number, timezone: string): string {
  return dayReader(timezone)(moment);
}

export function nextDay(day: string): string {
  return new Date(Date.parse(day) + DAY_MS).toISOString().slice(0, 10);
}

/** How many days `to` is after `from`: negative if it is before. */
export function daysBetween(from: string, to: string): number {
  return (Date.parse(to) - Date.parse(from)) / DAY_MS;
}

/** The first moment of `day` in `timezone`. */
export function startOfDay(day: string, timezone: string): number {
  const read = dayReader(timezone);
  // Searched for, as a day whose midnight the clocks skip starts later. No timezone is a day or more from UTC.
  let before = Date.parse(day) - DAY_MS;
  let within = Date.parse(day) + DAY_MS;
  while (within - before > 1000) {
    const middle = before + Math.floor((within - before) / 2000) * 1000;
    if (read(middle) < day) before = middle;
    else within = middle;
  }
  return within;
}
