// What the server sends, written by hand to match src/calcify/api/schemas.py. Days, times and durations are the ISO 8601
// strings the server sends.

export interface Member {
  id: string;
  name: string;
}

export interface Me extends Member {
  admin: boolean;
}

export interface TaskList {
  id: string;
  name: string;
}

export interface Alarm {
  before_due: string;
}

export interface Task {
  list_id: string;
  uid: string;
  etag: string;
  summary: string;
  description: string | null;
  due: string | null;
  start: string | null;
  status: 'NEEDS-ACTION' | 'COMPLETED' | 'CANCELLED';
  completed: string | null;
  priority: number;
  categories: string[];
  alarm: Alarm | null;
  template_id: string | null;
  prev_uid: string | null;
  assignee: string | null;
  state: 'in-progress' | 'blocked' | null;
  blocked_reason: string | null;
  one_time: boolean;
}

export interface FinishedTask extends Task {
  finished_at: string;
}

export type Schedule =
  | {
      kind: 'calendar';
      pattern: string;
      starts: string | null;
      time: string | null;
      weekend: 'keep' | 'before' | 'after';
    }
  | { kind: 'after_completion'; interval: string; time: string | null }
  | { kind: 'none' };

export type AssigneeRule =
  { kind: 'fixed'; member: string } | { kind: 'rotation'; members: string[] } | { kind: 'nobody' };

export type ActionDue = { kind: 'schedule' } | { kind: 'offset'; offset: string };

export type DueRule = { kind: 'same_day' } | { kind: 'window'; length: string } | { kind: 'no_deadline' };

/** Only the fields the action sets are present. */
export interface InstanceChanges {
  summary?: string;
  description?: string | null;
  priority?: number | null;
  categories?: string[] | null;
  alarm?: Alarm | null;
  assignee?: string | null;
}

export type Action =
  | { kind: 'create'; template_id: string; due: ActionDue; list_id: string | null }
  | { kind: 'update'; template_id: string; changes: InstanceChanges };

export interface Template {
  id: string;
  summary: string;
  description: string | null;
  priority: number;
  categories: string[];
  alarm: Alarm | null;
  list_id: string;
  schedule: Schedule;
  due_rule: DueRule;
  assignee: AssigneeRule;
  on_completed: Action[];
}

export interface Snapshot {
  members: Member[];
  lists: TaskList[];
  templates: Template[];
  tasks: Task[];
  timezone: string;
}

export interface TaskRemoved {
  list_id: string;
  uid: string;
  reason: 'completed' | 'skipped' | 'deleted';
}
