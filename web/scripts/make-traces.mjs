// Invents the last runs of an invented platform, in the format of a real collector. Same platform, same runs.
const SECOND = 1000;
const MINUTE = 60 * SECOND;
const DAY = 24 * 60 * MINUTE;
const TASKS = { extract: ['raw'], dbt_build: ['staging', 'intermediate', 'mart'], deliver: ['output'] };
const KIND = { raw: 'load', output: 'delivery' };
const REASONS = [
  'Division by zero in column margin',
  'Connection reset by the server after 30 s',
  'Query used more than its 4 GB of memory',
];

function randomFrom(text) {
  let s = [...text].reduce((h, c) => Math.imul(h ^ c.charCodeAt(0), 16777619), 2166136261);
  return () => {
    s = (s + 0x6d2b79f5) | 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const hex = (random, length) => Array.from({ length }, () => Math.floor(random() * 16).toString(16)).join('');

/** A large platform runs as one nightly build, a smaller one as a pipeline per domain. */
export function makeTraces(graph) {
  const large = graph.nodes.length > 300;
  const now = Date.parse(graph.generated_at);
  const pipelines = Map.groupBy(
    graph.nodes.filter((n) => n.stage !== 'source'),
    (n) => (large ? 'nightly_build' : `${n.domain}_daily`),
  );
  const head = {
    schema_version: '1',
    platform: graph.platform,
    generated_at: graph.generated_at,
    audience: 'internal',
  };
  const traces = [...pipelines].flatMap(([name, nodes], p) =>
    Array.from({ length: large ? 6 : 12 }, (_, back) => {
      const random = randomFrom(`${name} ${back}`);
      const start = now - 55 * MINUTE - back * DAY + p * 6 * MINUTE + random() * MINUTE;
      return {
        ...head,
        ...simulate({ name, nodes, graph, start, random, usual: randomFrom(name), newest: !back }),
      };
    }),
  );
  const list = traces.map((t) => t.summary).sort((a, b) => b.start.localeCompare(a.start));
  return { list: { ...head, traces: list }, traces };
}

function simulate({ name, nodes, graph, start, random, usual, newest }) {
  const spans = [];
  const add = (parent, name, kind, more) => {
    const step = parent ? `${parent.step}/${name}` : name;
    const span = {
      id: hex(random, 16),
      parent: parent?.id,
      name,
      step,
      kind,
      status: 'ok',
      ...more,
      seen_by: ['otel'],
    };
    spans.push(span);
    return span;
  };
  const reads = new Map(nodes.map((n) => [n.id, []]));
  for (const e of graph.edges) reads.get(e.to)?.push(e.from);
  const by = new Map(); // the span that wrote each table
  const root = add(null, name, 'pipeline', { tool: 'airflow', start });
  let now = start + 1.5 * SECOND;
  let previous;
  for (const [task, stages] of Object.entries(TASKS)) {
    const own = new Map(nodes.filter((n) => stages.includes(n.stage)).map((n) => [n.id, n]));
    if (!own.size) continue;
    const began = now + (3 + random() * 9) * SECOND;
    const top = add(root, task, 'task', { tool: 'airflow', queued_at: now, start: began });
    if (previous) top.after = [{ span: previous.id, why: 'order' }];
    const pod = began + (5 + random() * 12) * SECOND;
    add(top, 'start container', 'pod', { tool: 'kubernetes', start: began, end: pod });
    const count = own.size > 200 ? 16 : own.size > 60 ? 8 : 4;
    const threads = Array(count).fill(pod);
    while (own.size) {
      // the table that can start first goes to the thread that is free first
      let next = null;
      for (const [id, node] of own) {
        const before = reads.get(id);
        if (before.some((r) => own.has(r))) continue;
        const ready = Math.max(pod, ...before.map((r) => by.get(r)?.end ?? 0));
        if (!next || ready < next.ready)
          next = { node, ready, before: before.map((r) => by.get(r)).filter(Boolean) };
      }
      const { node, ready, before } = next;
      own.delete(node.id);
      const after = before.map((s) => ({ span: s.id, why: 'data', node: s.writes[0], derived: true }));
      const facts = {
        tool: task === 'dbt_build' ? 'dbt' : 'extractor',
        writes: [node.id],
        reads: reads.get(node.id),
        after,
      };
      const kind = KIND[node.stage] ?? 'model';
      if (before.some((s) => s.status !== 'ok')) {
        by.set(node.id, add(top, node.name, kind, { ...facts, status: 'blocked' }));
        continue;
      }
      const slot = threads.indexOf(Math.min(...threads));
      const from = Math.max(ready, threads[slot]) + 80;
      const heavy = 0.4 + usual() * 0.9 + (usual() < 0.08 ? 5 : 0);
      const took = (node.history?.at(-1)?.duration_s ?? 8) * heavy * (0.85 + random() * 0.3) * SECOND;
      const fails = newest ? node.status === 'failed' : random() < 0.0015;
      const again = fails || random() < 0.02;
      const reason = again && REASONS[Math.floor(random() * REASONS.length)];
      const span = add(top, node.name, kind, {
        ...facts,
        worker: `Thread-${slot + 1}`,
        queued_at: ready,
        start: from,
      });
      let at = from;
      if (again) {
        const cut = at + took * 0.6;
        const first = add(span, 'attempt 1', 'attempt', {
          status: 'failed',
          status_reason: reason,
          start: at,
          end: cut,
        });
        at = cut + 5 * SECOND;
        const status = fails ? 'failed' : 'ok';
        const retry = [{ span: first.id, why: 'retry' }];
        add(span, 'attempt 2', 'attempt', {
          status,
          queued_at: cut,
          start: at,
          end: at + took,
          after: retry,
        });
      }
      span.end = at + took;
      if (fails) Object.assign(span, { status: 'failed', status_reason: reason });
      else if (node.rows) span.rows = node.rows;
      by.set(node.id, span);
      at = span.end;
      for (let i = 0; i < (node.tests_run ?? 0) && !fails; i++) {
        const end = at + (0.2 + random() * 1.5) * SECOND;
        const link = [{ span: span.id, why: 'data', node: node.id }];
        add(top, `test_${node.name}_${i + 1}`, 'test', {
          worker: span.worker,
          checks: [node.id],
          start: at,
          end,
          after: link,
        });
        at = end;
      }
      threads[slot] = at;
    }
    top.end = Math.max(...threads, pod);
    if (spans.some((s) => s.parent === top.id && s.status === 'failed')) top.status = 'failed';
    now = top.end + 800;
    previous = top;
  }
  root.end = now;
  if (spans.some((s) => s.status === 'failed' && s.kind === 'task')) root.status = 'failed';
  for (const s of spans)
    for (const key of ['queued_at', 'start', 'end']) if (s[key]) s[key] = new Date(s[key]).toISOString();
  const tables = [...by].map(([node, { id, status, start, end, rows }]) => ({
    node,
    span: id,
    status,
    start,
    end,
    rows,
  }));
  const summary = {
    id: hex(random, 32),
    name,
    status: root.status,
    start: root.start,
    end: root.end,
    trigger: { kind: 'schedule' },
    spans: spans.length,
    failed: spans.filter((s) => s.status === 'failed').length,
    tables,
  };
  return { summary, spans };
}
