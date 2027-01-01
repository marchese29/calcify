// The event stream (design doc 7.1), read from the bytes of a `fetch` response.

import type { Member, Snapshot, Task, TaskList, TaskRemoved, Template } from './types';

interface EventData {
  snapshot: Snapshot;
  'task.upserted': Task;
  'task.removed': TaskRemoved;
  'template.upserted': Template;
  'template.removed': Template;
  'list.upserted': TaskList;
  'list.removed': TaskList;
  'member.upserted': Member;
  'member.removed': Member;
}

export type ServerEvent = { [Name in keyof EventData]: { name: Name; data: EventData[Name] } }[keyof EventData];

const EVENT_NAMES: Record<keyof EventData, true> = {
  snapshot: true,
  'task.upserted': true,
  'task.removed': true,
  'template.upserted': true,
  'template.removed': true,
  'list.upserted': true,
  'list.removed': true,
  'member.upserted': true,
  'member.removed': true,
};

// The server sends one `event:` line and one `data:` line to a frame, and a keep-alive is a comment.
function parseFrame(frame: string): ServerEvent | undefined {
  const fields = new Map(frame.split('\n').map((line) => line.split(/: (.*)/s, 2) as [string, string]));
  const name = fields.get('event');
  if (name === undefined || !Object.hasOwn(EVENT_NAMES, name)) return undefined;
  return { name, data: JSON.parse(fields.get('data')!) } as ServerEvent;
}

/**
 * The events of a stream, ending when the server finishes the response. Throws when reading fails, as when the request
 * is aborted, and when an event's data is not JSON. `onBytes` is called for every arrival of bytes, keep-alives too.
 */
export async function* readEvents(response: Response, onBytes: () => void): AsyncGenerator<ServerEvent, void> {
  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let unread = '';
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      onBytes();
      const frames = (unread + decoder.decode(value, { stream: true })).split('\n\n');
      unread = frames.pop()!;
      for (const frame of frames) {
        const event = parseFrame(frame);
        if (event) yield event;
      }
    }
  } finally {
    // Cancelling a broken stream rejects with what broke it, which `read` has already thrown.
    await reader.cancel().catch(() => undefined);
  }
}
