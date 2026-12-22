import type { ListFile, Run, Span, SpanFile, SummaryFile, Trace, TraceFile } from './types.ts';

const ms = (at?: string) => (at ? Date.parse(at) : undefined);

function toRun(file: SummaryFile, made: number): Run {
  const visits = file.tables.map((t) => {
    const start = ms(t.start);
    return { ...t, start, end: ms(t.end) ?? (start && made) };
  });
  const start = ms(file.start) ?? ms(file.queued_at) ?? made;
  return {
    id: file.id,
    name: file.name,
    status: file.status,
    reason: file.status_reason,
    trigger: file.trigger?.kind,
    start,
    end: ms(file.end) ?? Math.max(start, made),
    spans: file.spans,
    visits: new Map(visits.map((v) => [v.node, v])),
  };
}

/** traces.json, newest run first. */
export const readRuns = (file: ListFile): Run[] => {
  const made = Date.parse(file.generated_at);
  return file.traces.map((t) => toRun(t, made)).sort((a, b) => b.start - a.start);
};

/** traces/<id>.json, with every span joined to its parent. */
export function readTrace(file: TraceFile): Trace {
  const made = Date.parse(file.generated_at);
  const toSpan = (s: SpanFile): Span => {
    const start = ms(s.start);
    return {
      ...s,
      reason: s.status_reason,
      queued: ms(s.queued_at),
      start,
      end: ms(s.end) ?? (start && made),
      parent: undefined,
      children: [],
      writes: s.writes ?? [],
      checks: s.checks ?? [],
      after: s.after ?? [],
    };
  };
  const byId = new Map(file.spans.map((s) => [s.id, toSpan(s)]));
  const tests = new Map<string, Span[]>();
  let root: Span | undefined;
  for (const { id, parent } of file.spans) {
    const span = byId.get(id)!;
    span.parent = parent ? byId.get(parent) : undefined;
    if (span.parent) span.parent.children.push(span);
    else root ??= span;
    for (const node of span.checks) tests.set(node, [...(tests.get(node) ?? []), span]);
  }
  const trace = { run: toRun(file.summary, made), root: root!, byId, tests };
  return { ...trace, slow: slowPath(trace) };
}

/** Back from the last thing that finished, each time to what it waited for the longest. */
function slowPath({ root, byId }: Pick<Trace, 'root' | 'byId'>): Set<string> {
  const path = new Set<string>();
  const last = (list: Span[]) =>
    list.reduce<Span | undefined>((a, b) => (b.end && (!a || b.end > a.end!) ? b : a), undefined);
  let at = last(root.children);
  while (at && !path.has(at.id)) {
    path.add(at.id);
    // what counts inside a task is the part of it that finished last
    const inside: Span | undefined = last(
      at.children.filter((c) => c.kind !== 'operation' && !path.has(c.id)),
    );
    const { start = 0 } = at;
    const before = last(
      at.after
        .flatMap((l) => (!l.trace && l.span && byId.get(l.span)) || [])
        .filter((s) => s.end! <= start + 50),
    );
    at = inside ?? before ?? climb(at, path, byId, last);
  }
  return path;
}

/** Nothing inside the task came before this, so go on with what the task itself waited for. */
function climb(
  from: Span,
  path: Set<string>,
  byId: Map<string, Span>,
  last: (list: Span[]) => Span | undefined,
): Span | undefined {
  for (let up = from.parent; up; up = up.parent) {
    const before = last(up.after.flatMap((l) => (!l.trace && l.span && byId.get(l.span)) || []));
    if (before && !path.has(before.id)) return before;
  }
  return undefined;
}
