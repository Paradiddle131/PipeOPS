import type {
  Change,
  Gaps,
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
    runId: file.run_id,
    status: file.status,
    reason: file.status_reason,
    trigger: file.trigger?.kind,
    cause: file.cause,
    dataOf: from && from !== new Date(start).toISOString().slice(0, 10) ? Date.parse(from) : undefined,
    period: ms(file.data_from),
    start,
    end: ms(file.end) ?? Math.max(start, made),
    waited: (file.waited_s ?? 0) * 1000,
    spans: file.spans,
    steps: (file.steps ?? []).map(timed).map((s) => ({ ...s, waits: s.kind === 'wait' })),
    visits: new Map(visits.map((v) => [v.node, v])),
  };
}

/** The run that a link from Airflow is about. A plus in an address may have become a space. */
export function runOf(runs: Run[], dag: string, dagRun: string | null): Run | undefined {
  const plain = (id?: string) => id?.replaceAll(' ', '+');
  return runs.find((r) => r.name === dag && (!dagRun || plain(r.runId) === plain(dagRun)));
}

type Known = Map<string, { said: string; run: Run }>;

/**
 * traces.json, newest run first. `made` is until when a run that is going is known to go on. Of the runs that are
 * `known`, those that ended stay the same object for as long as the file says the same about them.
 */
export function readRuns(
  file: ListFile,
  made = Date.parse(file.generated_at),
  known: Known = new Map(),
): Run[] {
  const runs = file.traces.map((t) => {
    const said = JSON.stringify(t);
    const before = known.get(t.id);
    if (before?.said === said && t.end) return before.run;
    const run = toRun(t, made);
    known.set(t.id, { said, run });
    return run;
  });
  return runs.sort((a, b) => b.start - a.start);
}

/** What still goes wrong is in front. */
export const readProblems = (file: ListFile) => new Map((file.problems ?? []).map((p) => [p.id, p]));

/** The late tables of traces.json by their id, the first one due in front. */
export const readLate = (file: ListFile) =>
  new Map((file.late ?? []).map((l): [string, LateFile] => [l.node, l]));

/** The tables whose rows look wrong by their id, the furthest off in front. */
export const readOdd = (file: ListFile) => new Map((file.counts ?? []).map((c) => [c.node, c]));

function byNode<T extends { node: string }>(list: T[] = []) {
  const by = new Map<string, T[]>();
  for (const one of list) by.set(one.node, [...(by.get(one.node) ?? []), one]);
  return by;
}
/** What tests let through, by the table they are about. */
export const readWarnings = (file: ListFile) => byNode(file.warnings);
/** The tables further up that something is wrong with, by what is built on them. */
export const readCarried = (file: ListFile) => byNode(file.carried);

/** What pipelines left out and tables lack, among all the periods they should have. */
export function readGaps(file: ListFile): Gaps {
  const gaps: Gaps = { pipelines: new Map(), tables: new Map() };
  for (const { pipeline, every, none, tables } of file.gaps ?? []) {
    const ran = file.traces.filter((t) => t.name === pipeline && t.data_from);
    const dueFor = (runs: SummaryFile[]) =>
      [...new Set([...runs.map((t) => t.data_from!), ...none].map((at) => Date.parse(at)))].sort(
        (a, b) => a - b,
      );
    const lacks = (list: string[]) => new Set(list.map((at) => Date.parse(at)));
    gaps.pipelines.set(pipeline, { pipeline, every, due: dueFor(ran), lacks: lacks(none) });
    for (const { node, lacks: list } of tables) {
      const wrote = ran.filter((t) => t.tables.some((v) => v.node === node));
      gaps.tables.set(node, { pipeline, every, due: dueFor(wrote), lacks: lacks(list) });
    }
  }
  return gaps;
}

/** traces/<id>.json, with every span joined to its parent. */
export function readTrace(file: TraceFile, made = Date.parse(file.generated_at)): Trace {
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
