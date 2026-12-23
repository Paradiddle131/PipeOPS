// Invents the last runs of an invented platform, in the format of a real collector. Same platform, same runs.
import { randomFrom as seeded } from './random.mjs';

const SECOND = 1000;
const MINUTE = 60 * SECOND;
const DAY = 24 * 60 * MINUTE;
/** How long the build that is late waited for its container. */
const WAITED = 28 * MINUTE;
const TASKS = { extract: ['raw'], dbt_build: ['staging', 'intermediate', 'mart'], deliver: ['output'] };
const KIND = { raw: 'load', output: 'delivery' };
/** What the tool says, and what a collector makes of it. */
const REASONS = [
  {
    quote: 'Division by zero in column margin',
    kind: 'data',
    sure: 'likely',
    text: (name, from) => `${from ?? name} has rows where margin is 0`,
  },
  {
    quote: 'Connection reset by the server after 30 s',
    kind: 'unreachable',
    sure: 'known',
    text: (name) => `${name} could not be written: the server did not answer`,
  },
  {
    quote: 'Query used more than its 4 GB of memory',
    kind: 'killed',
    sure: 'known',
    text: (name) => `${name} ran out of memory`,
  },
];

/** What the log of a dbt step says about it. */
const logFor = ({ name, file = `models/${name}.sql` }, { quote }) => ({
  tail: [`  Database Error in model ${name} (${file})`, `  ${quote}`],
  of: 140 + name.length * 9,
});

const randomFrom = (text) =>
  seeded([...text].reduce((h, c) => Math.imul(h ^ c.charCodeAt(0), 16777619), 2166136261));
const hex = (random, length) => Array.from({ length }, () => Math.floor(random() * 16).toString(16)).join('');

/** A large platform runs as one nightly build, a smaller one as a pipeline per domain. */
export function makeTraces(graph) {
  const large = graph.nodes.length > 300;
  const now = Date.parse(graph.generated_at);
  const pipelines = Map.groupBy(
    graph.nodes.filter((n) => n.stage !== 'source'),
    (n) => (large ? 'nightly_build' : `${n.domain}_daily`),
  );
  // the pipeline that starts last is still going, as its build got no room on the cluster for a while
  const going = large ? undefined : [...pipelines.keys()].at(-1);
  const head = {
    schema_version: '1',
    platform: graph.platform,
    generated_at: graph.generated_at,
    audience: 'internal',
  };
  const usually = makeOdd(graph, going);
  warnSome(graph, going);
  const traces = [...pipelines].flatMap(([name, nodes], p) =>
    Array.from({ length: large ? 6 : 12 }, (_, back) => {
      const random = randomFrom(`${name} ${back}`);
      const start = now - 55 * MINUTE - back * DAY + p * 6 * MINUTE + random() * MINUTE;
      return {
        ...head,
        ...simulate({
          name,
          nodes,
          graph,
          start,
          random,
          usual: randomFrom(name),
          odd: randomFrom(`odd ${name} ${back}`),
          usually,
          back,
          ...(!back && name === going && { now }),
        }),
      };
    }),
  );
  const { late } = traces.find((t) => t.late) ?? {};
  for (const t of traces) delete t.late;
  for (const { summary, analysis } of traces) {
    const seconds = traces
      .filter((t) => t.summary.name === summary.name && t.summary.start < summary.start)
      .map(({ summary: s }) => (Date.parse(s.end) - Date.parse(s.start)) / SECOND - s.waited_s)
      .sort((a, b) => a - b);
    if (seconds.length < 3) analysis.changes = [];
    else Object.assign(analysis, { usual_s: seconds[seconds.length >> 1], past_runs: seconds.length });
  }
  const list = traces.map((t) => t.summary).sort((a, b) => b.start.localeCompare(a.start));
  const problems = problemsOf(traces, graph);
  const again = againFor(problems, traces, graph);
  const counts = countsOf(list, graph, usually);
  const warnings = warningsOf(traces, graph);
  const carried = carriedFrom([...counts, ...warnings], graph);
  return { list: { ...head, traces: list, problems, late, counts, warnings, carried, again }, traces };
}

/** Of usual, what the last run left in a few tables that went well. */
const ODD = [0.12, 3.4, 0];
/** Changes their rows in the graph. Returns what each had before. */
function makeOdd(graph, going) {
  const fine = graph.nodes.filter(
    (n) => n.status === 'ok' && n.stage === 'mart' && `${n.domain}_daily` !== going && n.rows > 5000,
  );
  const usually = new Map();
  for (const share of ODD.slice(0, fine.length)) {
    const [node] = fine.splice(Math.floor(randomFrom(`rows ${share}`)() * fine.length), 1);
    usually.set(node.id, node.rows);
    node.rows = Math.round(node.rows * share);
  }
  return usually;
}
const WARN = 3;
/** The first test of a few tables lets bad rows through, more of them from night to night. */
function warnSome(graph, going) {
  const fine = graph.nodes.filter(
    (n) => n.status === 'ok' && n.stage === 'intermediate' && n.tests_run && `${n.domain}_daily` !== going,
  );
  for (const n of fine.slice(0, WARN)) n.tests_warned = 1;
}
function warningsOf(traces, graph) {
  const byStart = [...traces].sort((a, b) => a.summary.start.localeCompare(b.summary.start));
  return graph.nodes
    .filter((n) => n.tests_warned)
    .flatMap(({ id: node }) => {
      const found = byStart.flatMap(({ summary, spans }) =>
        spans.filter((s) => s.warned && s.checks[0] === node && s.end).map((s) => [summary.id, s]),
      );
      if (!found.length) return [];
      const [trace, { id: span, name: test, failures }] = found.at(-1);
      const runs = found.map(([trace, s]) => ({ trace, rows: s.failures }));
      const text = `${failures} rows without customer_id`;
      return { node, test, text, trace, span, since: found[0][1].start, runs };
    });
}
function countsOf(list, graph, usually) {
  return [...usually].flatMap(([node, usual]) => {
    const last = list.find((t) => t.tables.some((v) => v.node === node));
    const { status, rows, span, start } = last.tables.find((v) => v.node === node);
    if (status !== 'ok') return [];
    const follows = rows > usual ? graph.edges.find((e) => e.to === node)?.from : undefined;
    return { node, trace: last.id, span, rows, usual, follows, since: start };
  });
}

/** Everything built on tables that look wrong, and the columns it ends up in: made up, but the same every time. */
function carriedFrom(wrong, graph) {
  return wrong.flatMap(({ node: from }) => {
    const random = randomFrom(`carried ${from}`);
    const reached = new Set([from]);
    for (const at of reached) for (const e of graph.edges) if (e.from === at) reached.add(e.to);
    return graph.nodes
      .filter((n) => n.id !== from && reached.has(n.id))
      .map(({ id: node, columns = [], parts }) => {
        const some = parts ? [] : columns.filter(() => random() < 0.4).map((c) => c.name);
        return { node, from, ...(some.length && some.length < columns.length && { columns: some }) };
      });
  });
}

const TO_FIX = ['data', 'schema', 'permission', 'code'];
/** For each open problem the last runs of all pipelines that it reaches, from the first task that has to change. */
function againFor(problems, traces, graph) {
  const stages = new Map(graph.nodes.map((n) => [n.id, n.stage]));
  const newest = [...traces].sort((a, b) => b.summary.start.localeCompare(a.summary.start));
  const runs = [...new Map(newest.map((t) => [t.summary.name, t])).keys()]
    .map((name) => newest.find((t) => t.summary.name === name).summary)
    .sort((a, b) => a.start.localeCompare(b.start));
  return problems
    .filter((p) => !p.times[0].over)
    .map(({ id, kind, failed, held_up }) => {
      const reached = new Set([...failed, ...held_up]);
      const steps = runs.flatMap(({ id: run, name: pipeline, start, tables }) => {
        const nodes = tables.map((t) => t.node).filter((at) => reached.has(at));
        if (!nodes.length) return [];
        const task = Object.keys(TASKS).find((t) => nodes.some((at) => TASKS[t].includes(stages.get(at))));
        const day = start.slice(0, 10);
        const which = `--start-date ${day} --end-date ${day} --task-regex ${task} --downstream`;
        const sent = nodes.filter((at) => stages.get(at) === 'output' && !failed.includes(at));
        return {
          ...{ pipeline, how: 'again', from: [task], every: 'day', periods: [`${day}T00:00:00Z`] },
          ...{ runs: [run], tables: nodes, ...(sent.length && { sent }) },
          commands: [`airflow tasks clear ${pipeline} ${which}`],
        };
      });
      const own = steps.findIndex((s) => s.tables.some((at) => failed.includes(at)));
      steps.unshift(...steps.splice(own, 1));
      return { for: [{ problem: id }], ...(TO_FIX.includes(kind) && { first: 'fix' }), steps };
    });
}

/** Failures with one cause, over all runs. A table that a later run wrote well is over it. */
function problemsOf(traces, graph) {
  const alike = new Map();
  for (const trace of [...traces].sort((a, b) => a.summary.start.localeCompare(b.summary.start)))
    for (const cause of trace.analysis.causes ?? []) {
      const [failed] = trace.spans.find((s) => s.id === cause.span).writes;
      alike.set(cause.problem, [...(alike.get(cause.problem) ?? []), { trace, cause, failed }]);
    }
  const found = [...alike.values()].map((failures) => {
    const times = [];
    for (const { trace, cause, failed } of failures) {
      const since = trace.spans.find((s) => s.id === cause.span).start;
      const good = traces
        .flatMap((t) => t.summary.tables)
        .filter((t) => t.node === failed && t.status === 'ok' && t.start > since)
        .map((t) => t.end)
        .sort();
      const [time] = times;
      if (time && !(time.over < since)) {
        Object.assign(time, { last: since, over: good[0] });
        time.runs.unshift(trace.summary.id);
      } else times.unshift({ since, last: since, over: good[0], runs: [trace.summary.id] });
    }
    const { trace, cause, failed } = failures.at(-1);
    const { problem: id, kind, sure, text, span, node } = cause;
    const held = new Set([failed]);
    for (const at of held) for (const e of graph.edges) if (e.from === at) held.add(e.to);
    return {
      ...{ id, kind, sure, text, trace: trace.summary.id, span },
      ...{ began: [node], failed: [failed], held_up: [...held].slice(1), times },
    };
  });
  const over = (p) => (p.times[0].over ? Date.parse(p.times[0].over) : Number.MAX_SAFE_INTEGER);
  return found.sort((a, b) => over(b) - over(a) || b.times[0].last.localeCompare(a.times[0].last));
}

function simulate({ name, nodes, graph, start, random, usual, usually, odd, back, now: cut }) {
  const spans = [];
  const [causes, changes] = [[], []];
  const because = new Map(); // what each span had to wait for the longest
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
    const held = cut && task === 'dbt_build' ? WAITED : 0;
    const began = now + (3 + random() * 9) * SECOND + held;
    const top = add(root, task, 'task', { tool: 'airflow', queued_at: now, start: began });
    if (previous) top.after = [{ span: previous.id, why: 'order' }];
    if (held) changes.push({ span: top.id, what: 'queue', usual: 8, now: (began - now) / SECOND });
    because.set(top, last(spans.filter((s) => because.has(s) && s.kind !== 'task')));
    let pod = began + (5 + random() * 12) * SECOND;
    add(top, 'start container', 'wait', { tool: 'kubernetes', start: began, end: pod });
    if (task === 'dbt_build') {
      const parsed = pod + (0.5 + odd()) * Math.min(24, nodes.length) * SECOND;
      add(top, 'dbt starts up', 'wait', { tool: 'dbt', start: pod, end: parsed });
      pod = parsed;
    }
    const count = own.size > 200 ? 16 : own.size > 60 ? 8 : 4;
    const threads = Array(count).fill(pod);
    const busy = Array(count);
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
      const slower = odd() < 3 / nodes.length ? 2.5 + odd() * 2 : 1;
      const normal = (node.history?.at(-1)?.duration_s ?? 8) * heavy * (0.85 + random() * 0.3) * SECOND;
      const took = normal * slower;
      // what fails now may have failed for the same reason the nights before
      const fate = randomFrom(node.id);
      const lasts = node.status === 'failed' && back <= Math.floor(fate() * 4);
      const fails = lasts || (back > 0 && random() < 0.0015);
      const again = fails || random() < 0.02;
      const reason = again && REASONS[Math.floor((lasts ? fate() : random()) * REASONS.length)];
      const span = add(top, node.name, kind, {
        ...facts,
        worker: `Thread-${slot + 1}`,
        queued_at: ready,
        start: from,
      });
      const latest = before.reduce((a, b) => (!a || b.end > a.end ? b : a), undefined);
      because.set(span, threads[slot] > ready ? busy[slot] : latest);
      busy[slot] = span;
      if (slower > 1)
        changes.push({ span: span.id, what: 'slower', usual: normal / SECOND, now: took / SECOND });
      let at = from;
      if (again) {
        const cut = at + took * 0.6;
        const first = add(span, 'attempt 1', 'attempt', {
          status: 'failed',
          status_reason: reason.quote,
          log: logFor(node, reason),
          start: at,
          end: cut,
        });
        at = cut + 5 * SECOND;
        const status = fails ? 'failed' : 'ok';
        const retry = [{ span: first.id, why: 'retry' }];
        add(span, 'attempt 2', 'attempt', {
          status,
          ...(fails && { log: logFor(node, reason) }),
          queued_at: cut,
          start: at,
          end: at + took,
          after: retry,
        });
      }
      span.end = at + took;
      if (fails) {
        Object.assign(span, { status: 'failed', status_reason: reason.quote });
        const { quote, kind, sure, text } = reason;
        const from = kind === 'data' ? before[0] : undefined;
        const began = from?.writes[0] ?? node.id;
        causes.push({
          span: span.id,
          node: began,
          kind,
          sure,
          text: text(node.name, from?.name),
          quote,
          problem: hex(randomFrom(`${kind} ${began}`), 12),
        });
      } else if (back && usually.has(node.id))
        span.rows = Math.round(usually.get(node.id) * (0.94 + randomFrom(`${node.id} ${back}`)() * 0.12));
      else if (node.rows !== undefined) span.rows = node.rows;
      by.set(node.id, span);
      at = span.end;
      for (let i = 0; i < (node.tests_run ?? 0) && !fails; i++) {
        const end = at + (0.2 + random() * 1.5) * SECOND;
        const link = [{ span: span.id, why: 'data', node: node.id }];
        add(top, `test_${node.name}_${i + 1}`, 'test', {
          worker: span.worker,
          checks: [node.id],
          ...(!i && node.tests_warned && { warned: true, failures: 40 - 3 * back }),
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
  const slow = [];
  for (let at = last([...because.keys()].filter((s) => s.kind !== 'task')); at; at = because.get(at)) {
    slow.unshift({ span: at.id, start: at.start, end: at.end });
    if (!because.get(at)) at = spans.find((s) => s.id === at.parent) ?? at;
  }
  if (spans.some((s) => s.status === 'failed' && s.kind === 'task')) root.status = 'failed';
  const done = (p) => !cut || p.start < cut;
  const spent = spentOn(slow.filter(done), spans, start, cut ?? now);
  const id = hex(random, 32);
  const late = cut && stopAt(cut, { id, name }, spans, by);
  for (const s of spans) for (const key of ['queued_at', 'start', 'end']) if (s[key]) s[key] = iso(s[key]);
  const tables = [...by].map(([node, { id, status, start, end, rows }]) => ({
    node,
    span: id,
    status,
    start,
    end,
    rows,
  }));
  const summary = {
    id,
    name,
    status: root.status,
    start: root.start,
    end: root.end,
    waited_s: spent.reduce(
      (sum, s) => sum + (s.what === 'queue' || s.what === 'schedule' ? s.seconds : 0),
      0,
    ),
    trigger: { kind: 'schedule' },
    spans: spans.length,
    failed: spans.filter((s) => s.status === 'failed').length,
    tables,
  };
  summary.steps = spans
    .filter((s) => s.parent === root.id)
    .map(({ name, kind, status, start, end }) => ({ name, kind, status, start, end }));
  if (causes.length) {
    const [{ text, sure, problem }] = causes;
    summary.cause = { text, sure, problem };
  }
  const held = new Set(causes.map((c) => spans.find((s) => s.id === c.span).writes[0]));
  for (const id of held) for (const e of graph.edges) if (e.from === id) held.add(e.to);
  const analysis = {
    changes: changes.filter((c) => c.what === 'queue' || spans.find((s) => s.id === c.span).end),
    spent,
    slow_path: slow.filter(done).map((p) => ({ span: p.span, start: iso(p.start), end: iso(p.end) })),
    ...(causes.length && { causes, held_up: [...held].slice(causes.length) }),
  };
  return { summary, spans, analysis, ...(late && { late }) };
}

const WHAT = { model: 'build', test: 'test', load: 'load', wait: 'start', delivery: 'other' };
/**
 * What the time of a run went to. Between two steps of the slow path something starts up or is tested, or other
 * steps work. Between two tasks nothing does.
 */
function spentOn(path, spans, start, end) {
  const spent = {};
  const add = (what, ms) => ms > 0 && (spent[what] = (spent[what] ?? 0) + ms / SECOND);
  const tasks = spans.filter((s) => s.parent === spans[0].id);
  const between = spans
    .filter((s) => s.kind === 'wait' || s.kind === 'test')
    .sort((a, b) => a.start - b.start);
  let at = start;
  const rest = (until) => {
    const beside = tasks.some((s) => s.start <= at && at < s.end);
    add(beside ? 'beside' : 'schedule', until - at);
  };
  const gap = (until) => {
    for (const s of between) {
      if (s.end <= at || s.start >= until) continue;
      if (s.name === 'start container') add('queue', s.start - at);
      else rest(s.start);
      add(WHAT[s.kind], Math.min(s.end, until) - Math.max(s.start, at));
      at = Math.max(at, Math.min(s.end, until));
    }
    rest(until);
    at = Math.max(at, until);
  };
  for (const p of path) {
    const until = Math.min(p.end, end);
    gap(p.start);
    add(WHAT[spans.find((s) => s.id === p.span).kind] ?? 'other', until - at);
    at = Math.max(at, until);
  }
  add('stop', end - at);
  const parts = Object.entries(spent).map(([what, seconds]) => ({ what, seconds }));
  return parts.sort((a, b) => b.seconds - a.seconds);
}
/** Forgets what a run will do after `now`, and says when the tables it still has to write will come. */
function stopAt(now, { id, name }, spans, by) {
  const build = spans.find((s) => s.name === 'dbt_build');
  const late = [...by]
    .filter(([, s]) => s.end > now)
    .sort(([, a], [, b]) => a.end - b.end)
    .map(([node, { end }]) => ({
      node,
      usual: iso(end - WAITED),
      expected: iso(end),
      earliest: iso(end - 0.1 * (end - now)),
      latest: iso(end + 0.4 * (end - now)),
      trace: id,
      span: build.id,
      sure: 'known',
      text: `dbt_build of ${name} waited ${Math.round(WAITED / MINUTE)} min to start`,
    }));
  for (const s of spans) {
    if (s.start > now)
      Object.assign(s, { status: 'queued', start: undefined, end: undefined, rows: undefined });
    else if (s.end > now) Object.assign(s, { status: 'running', end: undefined, rows: undefined });
    if (s.queued_at > now) s.queued_at = undefined;
  }
  return late;
}
const iso = (at) => (typeof at === 'number' ? new Date(at).toISOString() : at);
const last = (list) => list.reduce((a, b) => (b.end > (a?.end ?? 0) ? b : a), undefined);
