// What the Dashboard shows: the open tasks, in their groups and order, as the cards say them.

import type { Member, Snapshot, Task } from './api/types';
import { dayIn, daysBetween } from './live/day';
import type { Today } from './live/today';

export interface Card {
  key: string;
  title: string;
  mark: 'To do' | 'In progress' | 'Blocked';
  needs?: string;
  due?: { label: string; late: boolean };
  /** Absent if no member of the household has the task. */
  assignee?: { name: string; initial: string; own: boolean };
}

export interface Group {
  name: string;
  heading: string;
  cards: Card[];
}

export type DashboardView = { kind: 'loading' } | { kind: 'empty' } | { kind: 'groups'; groups: Group[] };

/** A task with what places it. `days` runs from today to the due day, and is absent with no deadline. */
interface Placed {
  task: Task;
  days: number | undefined;
  own: boolean;
}

/** The groups, top to bottom, each with the tasks that belong in it. */
const GROUPS: [name: string, holds: (days: number | undefined) => boolean][] = [
  ['Overdue', (days) => days !== undefined && days < 0],
  ['Today', (days) => days === 0],
  ['Coming up', (days) => days !== undefined && days > 0],
  ['No deadline', (days) => days === undefined],
];

// One fixed locale, so that the order does not depend on the phone's language.
const titles = new Intl.Collator('en', { sensitivity: 'accent' });

const byCodeUnits = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);

// Every task with no deadline is in the one group, so 0 stands in for its day.
const inOrder = (a: Placed, b: Placed) =>
  (a.days ?? 0) - (b.days ?? 0) ||
  Number(b.own) - Number(a.own) ||
  titles.compare(a.task.summary, b.task.summary) ||
  byCodeUnits(a.task.uid, b.task.uid) ||
  byCodeUnits(a.task.list_id, b.task.list_id);

/** A date is its own day. A time is the day it falls on in the household's `timezone`. */
function dueDay(due: string, timezone: string): string {
  return due.includes('T') ? dayIn(Date.parse(due), timezone) : due;
}

function dueLabel(days: number): Card['due'] {
  if (days < 0) return { label: `${-days}d late`, late: true };
  if (days === 0) return undefined;
  return { label: days === 1 ? 'Tomorrow' : `In ${days} days`, late: false };
}

function cardOf({ task, days, own }: Placed, members: Member[]): Card {
  const member = members.find(({ id }) => id === task.assignee);
  return {
    key: JSON.stringify([task.list_id, task.uid]),
    title: task.summary,
    mark: task.state === 'blocked' ? 'Blocked' : task.state === 'in-progress' ? 'In progress' : 'To do',
    needs: task.state === 'blocked' && task.blocked_reason ? `Needs: ${task.blocked_reason}` : undefined,
    due: days === undefined ? undefined : dueLabel(days),
    assignee: member && { name: member.name, initial: [...member.name][0]?.toUpperCase() ?? '', own },
  };
}

/** `household` and `today` are absent until the first snapshot. `me` is the signed-in member's id. */
export function dashboardOf(household: Snapshot | undefined, today: Today | undefined, me: string): DashboardView {
  if (!household || !today) return { kind: 'loading' };
  const { tasks, members, timezone } = household;
  const placed = tasks
    .map((task) => ({
      task,
      days: task.due === null ? undefined : daysBetween(today.day, dueDay(task.due, timezone)),
      own: task.assignee === me,
    }))
    .sort(inOrder);
  const groups = GROUPS.flatMap(([name, holds]) => {
    const cards = placed.filter(({ days }) => holds(days)).map((each) => cardOf(each, members));
    return cards.length > 0 ? [{ name, heading: `${name} · ${cards.length}`, cards }] : [];
  });
  if (groups.length > 0) return { kind: 'groups', groups };
  // With nothing open, it takes the finished tasks to say that there is nothing to do.
  if (!today.finished) return { kind: 'loading' };
  return today.finished.length === 0 ? { kind: 'empty' } : { kind: 'groups', groups };
}
