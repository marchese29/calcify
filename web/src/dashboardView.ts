// What the Dashboard shows: the open tasks and those done today, in their groups and order, as the cards say them,
// for the whole household or for the signed-in member alone.

import type { FinishedTask, Member, Snapshot, Task } from './api/types';
import { dayIn, daysBetween } from './live/day';
import type { Today } from './live/today';

interface CardBase {
  key: string;
  title: string;
  /** Absent if no member of the household has the task. */
  assignee?: { name: string; initial: string; own: boolean };
}

export interface OpenCard extends CardBase {
  mark: 'To do' | 'In progress' | 'Blocked';
  needs?: string;
  due?: { label: string; late: boolean };
}

export interface DoneCard extends CardBase {
  mark: 'Done';
  /** The time of day a done task was finished. */
  finishedAt: string;
}

export type Card = OpenCard | DoneCard;

export interface Group {
  name: string;
  /** Counts the whole group, also when it is cut. */
  heading: string;
  cards: Card[];
  /** What the button for the cards left out says. Absent if none are. */
  more?: string;
}

/** Whose chores the Dashboard shows: everybody's, or only the signed-in member's. */
export type Whose = 'household' | 'mine';

export type DashboardView = { kind: 'loading' } | { kind: 'empty'; text: string } | { kind: 'groups'; groups: Group[] };

/** A task with what places it. `days` runs from today to the due day, and is absent with no deadline. */
interface Placed {
  task: Task;
  days: number | undefined;
  own: boolean;
}

/** The cards that Coming up shows until it is opened. */
const COMING_UP_CUT = 3;

const NOTHING_TO_DO: Record<Whose, string> = { household: 'Nothing to do.', mine: 'Nothing of yours to do.' };

// One fixed locale, so that the order does not depend on the phone's language.
const titles = new Intl.Collator('en', { sensitivity: 'accent' });

const byCodeUnits = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);

const byTitle = (a: Task, b: Task) =>
  titles.compare(a.summary, b.summary) || byCodeUnits(a.uid, b.uid) || byCodeUnits(a.list_id, b.list_id);

// Every task with no deadline is in the one group, so 0 stands in for its day.
const inOrder = (a: Placed, b: Placed) =>
  (a.days ?? 0) - (b.days ?? 0) || Number(b.own) - Number(a.own) || byTitle(a.task, b.task);

const byFinish = (a: FinishedTask, b: FinishedTask) =>
  Date.parse(a.finished_at) - Date.parse(b.finished_at) || byTitle(a, b);

/** A date is its own day. A time is the day it falls on in the household's `timezone`. */
function dueDay(due: string, timezone: string): string {
  return due.includes('T') ? dayIn(Date.parse(due), timezone) : due;
}

function dueLabel(days: number): OpenCard['due'] {
  if (days < 0) return { label: `${-days}d late`, late: true };
  if (days === 0) return undefined;
  return { label: days === 1 ? 'Tomorrow' : `In ${days} days`, late: false };
}

/** What the card of any task says, open or done. */
function cardOf(task: Task, members: Member[], me: string): CardBase {
  const member = members.find(({ id }) => id === task.assignee);
  return {
    key: JSON.stringify([task.list_id, task.uid]),
    title: task.summary,
    assignee: member && { name: member.name, initial: [...member.name][0]?.toUpperCase() ?? '', own: member.id === me },
  };
}

function openCard({ task, days }: Placed, members: Member[], me: string): OpenCard {
  return {
    ...cardOf(task, members, me),
    mark: task.state === 'blocked' ? 'Blocked' : task.state === 'in-progress' ? 'In progress' : 'To do',
    needs: task.state === 'blocked' && task.blocked_reason ? `Needs: ${task.blocked_reason}` : undefined,
    due: days === undefined ? undefined : dueLabel(days),
  };
}

/** The cards of the done tasks, earliest finished first, each with its time in the household's `timezone`. */
function doneCards(finished: FinishedTask[], members: Member[], me: string, timezone: string): DoneCard[] {
  const time = new Intl.DateTimeFormat('en-US', { timeZone: timezone, hour: 'numeric', minute: '2-digit' });
  return [...finished].sort(byFinish).map((task) => ({
    ...cardOf(task, members, me),
    mark: 'Done',
    finishedAt: time.format(Date.parse(task.finished_at)),
  }));
}

/**
 * `household` and `today` are absent until the first snapshot. `me` is the signed-in member's id.
 * `comingUpOpen` says that Coming up is no longer cut.
 */
export function dashboardOf(
  household: Snapshot | undefined,
  today: Today | undefined,
  me: string,
  comingUpOpen: boolean,
  whose: Whose,
): DashboardView {
  if (!household || !today) return { kind: 'loading' };
  const { tasks, members, timezone } = household;
  // Every group, count and cut goes by what is shown, so the others are left out first.
  const shown = <T extends Task>(all: T[]) => (whose === 'mine' ? all.filter(({ assignee }) => assignee === me) : all);
  const placed = shown(tasks)
    .map((task) => ({
      task,
      days: task.due === null ? undefined : daysBetween(today.day, dueDay(task.due, timezone)),
      own: task.assignee === me,
    }))
    .sort(inOrder);
  const open = (holds: (days: number | undefined) => boolean) =>
    placed.filter(({ days }) => holds(days)).map((each) => openCard(each, members, me));
  // Top to bottom. `limit` is the most cards a group shows until it is opened; a group without one shows all.
  const groups = [
    { name: 'Overdue', cards: open((days) => days !== undefined && days < 0) },
    { name: 'Today', cards: open((days) => days === 0) },
    {
      name: 'Coming up',
      cards: open((days) => days !== undefined && days > 0),
      limit: comingUpOpen ? undefined : COMING_UP_CUT,
    },
    { name: 'Done today', cards: doneCards(shown(today.finished ?? []), members, me, timezone) },
    { name: 'No deadline', cards: open((days) => days === undefined) },
  ].flatMap(({ name, cards, limit = cards.length }) => {
    if (cards.length === 0) return [];
    const heading = `${name} · ${cards.length}`;
    if (cards.length <= limit) return [{ name, heading, cards }];
    return [{ name, heading, cards: cards.slice(0, limit), more: `+${cards.length - limit} more` }];
  });
  if (groups.length > 0) return { kind: 'groups', groups };
  // With nothing open, it takes the finished tasks to say that there is nothing to do.
  return today.finished ? { kind: 'empty', text: NOTHING_TO_DO[whose] } : { kind: 'loading' };
}
