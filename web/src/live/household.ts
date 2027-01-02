import type { ServerEvent } from '../api/events';
import type { Snapshot, Task } from '../api/types';

export type ChangeEvent = Exclude<ServerEvent, { name: 'snapshot' }>;

type Same<T> = (a: T, b: T) => boolean;

const sameId = (a: { id: string }, b: { id: string }) => a.id === b.id;

// Two lists can hold the same uid.
export const sameTask = (a: Pick<Task, 'list_id' | 'uid'>, b: Pick<Task, 'list_id' | 'uid'>) =>
  a.list_id === b.list_id && a.uid === b.uid;

function upsert<T>(items: T[], item: T, same: Same<T>): T[] {
  return items.some((held) => same(held, item))
    ? items.map((held) => (same(held, item) ? item : held))
    : [...items, item];
}

/** The household with one change of the event stream made to it. */
export function applyChange(household: Snapshot, event: ChangeEvent): Snapshot {
  const { members, lists, templates, tasks } = household;
  switch (event.name) {
    case 'task.upserted':
      return { ...household, tasks: upsert(tasks, event.data, sameTask) };
    case 'task.removed':
      return { ...household, tasks: tasks.filter((task) => !sameTask(task, event.data)) };
    case 'template.upserted':
      return { ...household, templates: upsert(templates, event.data, sameId) };
    case 'template.removed':
      return { ...household, templates: templates.filter((template) => !sameId(template, event.data)) };
    case 'list.upserted':
      return { ...household, lists: upsert(lists, event.data, sameId) };
    case 'list.removed':
      return { ...household, lists: lists.filter((list) => !sameId(list, event.data)) };
    case 'member.upserted':
      return { ...household, members: upsert(members, event.data, sameId) };
    case 'member.removed':
      return { ...household, members: members.filter((member) => !sameId(member, event.data)) };
  }
}
