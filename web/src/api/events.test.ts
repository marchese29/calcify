import { expect, test, vi } from 'vitest';

import { readEvents, type ServerEvent } from './events';

const NAMES = [
  'snapshot',
  'task.upserted',
  'task.removed',
  'template.upserted',
  'template.removed',
  'list.upserted',
  'list.removed',
  'member.upserted',
  'member.removed',
];

const KEEP_ALIVE = ': keep-alive\n\n';

const frame = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

const bytes = (text: string) => new TextEncoder().encode(text);

function responseOf(...pieces: Uint8Array[]): Response {
  return new Response(
    new ReadableStream({
      start(controller) {
        for (const piece of pieces) controller.enqueue(piece);
        controller.close();
      },
    }),
  );
}

/** A response the test feeds by hand. */
function openResponse(cancel?: () => void) {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({
    start(started) {
      controller = started;
    },
    cancel,
  });
  return { response: new Response(body), controller };
}

async function eventsOf(response: Response, onBytes = () => {}): Promise<ServerEvent[]> {
  const events: ServerEvent[] = [];
  for await (const event of readEvents(response, onBytes)) events.push(event);
  return events;
}

test.each(NAMES)('gives a %s event with its data', async (name) => {
  const events = await eventsOf(responseOf(bytes(frame(name, { name: 'Bins' }))));

  expect(events).toEqual([{ name, data: { name: 'Bins' } }]);
});

const stream =
  frame('member.upserted', { id: 'dan', name: 'Dån 🐈' }) +
  KEEP_ALIVE +
  frame('list.upserted', { id: 'home', name: 'Küche — 家' });

const expected = [
  { name: 'member.upserted', data: { id: 'dan', name: 'Dån 🐈' } },
  { name: 'list.upserted', data: { id: 'home', name: 'Küche — 家' } },
];

test('gives every event of a piece that holds several frames', async () => {
  expect(await eventsOf(responseOf(bytes(stream)))).toEqual(expected);
});

test('gives the same events wherever the bytes are cut', async () => {
  const whole = bytes(stream);

  for (let cut = 1; cut < whole.length; cut++) {
    const events = await eventsOf(responseOf(whole.slice(0, cut), whole.slice(cut)));

    expect(events, `cut at ${cut}`).toEqual(expected);
  }
});

test('gives the same events when the bytes come one at a time', async () => {
  const pieces = Array.from(bytes(stream), (byte) => Uint8Array.of(byte));

  expect(await eventsOf(responseOf(...pieces))).toEqual(expected);
});

test('reports a keep-alive as bytes and gives no event for it', async () => {
  const onBytes = vi.fn();

  const events = await eventsOf(responseOf(bytes(KEEP_ALIVE), bytes(KEEP_ALIVE)), onBytes);

  expect(events).toEqual([]);
  expect(onBytes).toHaveBeenCalledTimes(2);
});

test('reports bytes that do not finish a frame', async () => {
  const onBytes = vi.fn();

  await eventsOf(responseOf(bytes('event: snap'), bytes('shot\n')), onBytes);

  expect(onBytes).toHaveBeenCalledTimes(2);
});

test('skips an event with a name it does not know', async () => {
  const text = 'event: constructor\ndata: not JSON\n\n' + frame('list.removed', { id: 'home' });

  expect(await eventsOf(responseOf(bytes(text)))).toEqual([{ name: 'list.removed', data: { id: 'home' } }]);
});

test('fails on data that is not JSON, and cancels the response', async () => {
  const cancel = vi.fn();
  const { response, controller } = openResponse(cancel);
  controller.enqueue(bytes('event: snapshot\ndata: {"members":\n\n'));

  await expect(eventsOf(response)).rejects.toThrow(SyntaxError);
  expect(cancel).toHaveBeenCalled();
});

test('cancels the response when the caller stops reading', async () => {
  const cancel = vi.fn();
  const { response, controller } = openResponse(cancel);
  controller.enqueue(bytes(frame('task.removed', {})));

  for await (const event of readEvents(response, () => {})) {
    expect(event.name).toBe('task.removed');
    break;
  }

  expect(cancel).toHaveBeenCalled();
});

// `fetch` errors the body of an aborted request, and of one whose connection broke.
test.each([new DOMException('aborted', 'AbortError'), new TypeError('network error')])(
  'ends with the error when reading fails: $name',
  async (error) => {
    const { response, controller } = openResponse();
    const events = readEvents(response, () => {});
    const next = events.next();

    controller.error(error);

    await expect(next).rejects.toBe(error);
    expect(await events.next()).toEqual({ done: true, value: undefined });
  },
);

test('ends without an error when the server finishes the response', async () => {
  const events = readEvents(responseOf(), () => {});

  expect(await events.next()).toEqual({ done: true, value: undefined });
});
