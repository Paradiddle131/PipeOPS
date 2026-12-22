import type {
  Change,
  LateFile,
  ListFile,
  Run,
  Span,
  SpanFile,
  SummaryFile,
  Trace,
  TraceFile,
} from './types.ts';

const ms = (at?: string) => (at ? Date.parse(at) : undefined);

function toRun(file: SummaryFile, made: number): Run {
  const timed = <T extends { start?: string; end?: string }>(t: T) => {
    const start = ms(t.start);
    return { ...t, start, end: ms(t.end) ?? (start && made) };
  };
  const visits = file.tables.map(timed);
  const start = ms(file.start) ?? ms(file.queued_at) ?? made;
  const from = file.data_from?.slice(0, 10);
  return {
    id: file.id,
    name: file.name,
    status: file.status,
    reason: file.status_reason,
    trigger: file.trigger?.kind,
    cause: file.cause,
    dataOf: from && from !== new Date(start).toISOString().slice(0, 10) ? Date.parse(from) : undefined,
    start,
    end: ms(file.end) ?? Math.max(start, made),
    spans: file.spans,
    steps: (file.steps ?? []).map(timed).map((s) => ({ ...s, waits: s.kind === 'wait' })),
    visits: new Map(visits.map((v) => [v.node, v])),
  };
}

/** traces.json, newest run first. */
export const readRuns = (file: ListFile): Run[] => {
  const made = Date.parse(file.generated_at);
  return file.traces.map((t) => toRun(t, made)).sort((a, b) => b.start - a.start);
};

/** The late tables of traces.json by their id, the first one due in front. */
export const readLate = (file: ListFile) =>
  new Map((file.late ?? []).map((l): [string, LateFile] => [l.node, l]));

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
  const {
    usual_s,
    causes = [],
    held_up = [],
    slow_path = [],
    changes = [],
    spent = [],
  } = file.analysis ?? {};
  const slow = new Set<string>();
  for (const { span, trace } of slow_path)
    if (!trace) for (let up = byId.get(span); up; up = up.parent) slow.add(up.id);
  const changed = new Map<string, Change[]>();
  for (const c of changes) if (!c.trace) changed.set(c.span, [...(changed.get(c.span) ?? []), c]);
  return {
    run: toRun(file.summary, made),
    root: root!,
    byId,
    tests,
    slow,
    causes,
    held: new Set(held_up),
    behind: new Map(),
    changes: changed,
    spent,
    usual: usual_s && usual_s * 1000,
  };
}
