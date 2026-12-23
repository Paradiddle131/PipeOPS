// Writes invented platforms to public/graphs, to try the canvas at different sizes. Same size, same tables, every time.
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { makeAccess } from './make-access.mjs';
import { makeChanges } from './make-changes.mjs';
import { makeTraces } from './make-traces.mjs';

const NOW = Math.floor(Date.now() / 3_600_000) * 3_600_000 - 2 * 3_600_000;
const HOUR = 3_600_000;
const STAGES = ['source', 'raw', 'staging', 'intermediate', 'mart', 'output'];
const SHARE = { source: 0.1, raw: 0.2, staging: 0.21, intermediate: 0.18, mart: 0.19, output: 0.12 };
const DOMAINS = {
  sales: [['orders', 'order_items', 'quotes', 'refunds', 'discounts', 'baskets'], 'Shopify'],
  finance: [['invoices', 'payments', 'ledger_entries', 'cost_centers', 'budgets', 'fx_rates'], 'Stripe'],
  marketing: [['campaigns', 'ad_spend', 'email_sends', 'web_sessions', 'leads', 'attribution'], 'HubSpot'],
  customer: [['customers', 'addresses', 'consents', 'segments', 'loyalty', 'churn'], 'CRM'],
  supply: [
    ['shipments', 'suppliers', 'stock_levels', 'warehouses', 'purchase_orders', 'returns'],
    'MySQL stock',
  ],
  product: [['products', 'categories', 'prices', 'reviews', 'app_events', 'feature_usage'], 'Kafka events'],
  people: [['employees', 'payroll', 'absences', 'teams', 'positions', 'salary_bands'], 'HR system'],
  service: [['tickets', 'calls', 'agents', 'csat', 'sla_events', 'chat_logs'], 'Zendesk'],
};
const VARIANTS = ['', '_daily', '_hist', '_eu', '_us', '_delta', '_monthly', '_keys', '_enriched'];
const DELIVERY = ['dashboard', 'file_delivery', 'application'];

function randomFrom(seed) {
  let s = seed;
  return () => {
    s = (s + 0x6d2b79f5) | 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function nameOf(stage, domain, entity, system, kind) {
  const words = entity.replaceAll('_', ' ');
  if (stage === 'source') return `${system} ${words}`;
  if (stage === 'raw') return `raw_${domain}__${entity}`;
  if (stage === 'staging') return `stg_${domain}__${entity}`;
  if (stage === 'intermediate') return `int_${entity}_joined`;
  if (stage === 'mart') return `fct_${entity}`;
  if (kind === 'dashboard') return `${words[0].toUpperCase()}${words.slice(1)} dashboard`;
  return kind === 'file_delivery' ? `${entity}.csv` : `${words[0].toUpperCase()}${words.slice(1)} app`;
}

export function makePlatform(size) {
  const random = randomFrom(size);
  const pick = (list) => list[Math.floor(random() * list.length)];
  const names = Object.keys(DOMAINS).slice(0, size > 300 ? 8 : 5);
  const weight = names.map((_, i) => 1 / (1 + i * 0.18));
  const total = weight.reduce((a, b) => a + b);
  const nodes = [];
  const edges = [];
  const by = {};
  const joined = new Set();
  const link = (a, b) => {
    const key = `${a.id}>${b.id}`;
    if (a === b || joined.has(key)) return;
    joined.add(key);
    edges.push({ from: a.id, to: b.id, seen_by: ['dbt'] });
  };

  names.forEach((domain, d) => {
    const [entities, system] = DOMAINS[domain];
    by[domain] = {};
    for (const stage of STAGES) {
      const count = Math.max(1, Math.round((size * SHARE[stage] * weight[d]) / total));
      by[domain][stage] = Array.from({ length: count }, (_, i) => {
        const entity = entities[i % entities.length] + VARIANTS[Math.floor(i / entities.length)];
        const kind = { source: 'database', raw: 'table', output: DELIVERY[(i + d) % 3] }[stage] ?? 'model';
        const private_ = random() < (domain === 'people' ? 0.6 : domain === 'customer' ? 0.35 : 0.04);
        const sensitivity = private_ ? 'confidential' : 'internal';
        const own = stage !== 'source' && stage !== 'output';
        const tests = own ? Math.floor(random() * 9) : 0;
        const node = {
          id: `${domain}.${stage}.${entity}`,
          name: nameOf(stage, domain, entity, system, kind),
          kind,
          stage,
          domain,
          owner: `${domain[0].toUpperCase()}${domain.slice(1)} team`,
          status: stage === 'source' && random() < 0.3 ? 'unknown' : 'ok',
          sensitivity,
          sensitivity_inherited: sensitivity,
          columns: [],
          rows: Math.round(10 ** (2 + random() * 6)),
        };
        if (own) {
          const usual = 1 + random() * 40;
          node.tests_defined = node.tests_run = tests;
          node.tests_failed = 0;
          node.history = Array.from({ length: 7 }, (_, day) => ({
            at: new Date(NOW - (6 - day) * 24 * HOUR).toISOString(),
            state: day < 6 && random() < 0.02 ? 'error' : 'success',
            duration_s: Math.round(usual * (0.75 + random() * 0.5) * 10) / 10,
          }));
          node.last_run_at = node.history[6].at;
          const spent = node.history.reduce((sum, h) => sum + h.duration_s, 0);
          node.built = { runs: 7, seconds: Math.round(spent * 10) / 10 };
        }
        nodes.push(node);
        return node;
      });
    }
  });

  for (const domain of names) {
    const own = by[domain];
    const other = () => by[pick(names)];
    own.raw.forEach((t, i) => link(own.source[i % own.source.length], t));
    own.staging.forEach((t, i) => link(own.raw[i % own.raw.length], t));
    own.intermediate.forEach((t, i) => {
      link(own.staging[i % own.staging.length], t);
      for (let k = random() * 3; k > 0; k--) link(pick((random() < 0.18 ? other() : own).staging), t);
    });
    for (const t of own.staging)
      if (!edges.some((e) => e.from === t.id)) link(t, pick(random() < 0.6 ? own.intermediate : own.mart));
    own.mart.forEach((t, i) => {
      link(own.intermediate[i % own.intermediate.length], t);
      for (let k = random() * 3; k > 0; k--) link(pick((random() < 0.22 ? other() : own).intermediate), t);
    });
    own.output.forEach((t, i) => {
      link(own.mart[i % own.mart.length], t);
      if (random() < 0.4) link(pick(own.mart), t);
      if (random() < 0.12) link(pick(other().mart), t);
    });
  }
  for (const n of nodes) if (n.kind === 'dashboard') n.parts = charts(n, edges);
  breakSome(nodes, edges, pick, random, Math.max(2, Math.round(size / 230)));
  const count = (key) => nodes.reduce((sum, n) => ({ ...sum, [n[key]]: (sum[n[key]] ?? 0) + 1 }), {});
  return {
    schema_version: '1',
    platform: `made up, ${nodes.length} tables`,
    generated_at: new Date(NOW).toISOString(),
    audience: 'secret',
    counts: {
      nodes: nodes.length,
      edges: edges.length,
      by_stage: count('stage'),
      by_status: count('status'),
      by_sensitivity: count('sensitivity'),
    },
    nodes,
    edges,
  };
}

/** One chart for each table a dashboard reads, or three of the only one. */
function charts({ name, id }, edges) {
  const reads = edges.filter((e) => e.to === id).map((e) => e.from);
  const about = (at) => nameOf('output', '', at.split('.')[2], '', 'dashboard').replace(' dashboard', '');
  if (reads.length > 1) return reads.map((at) => ({ name: about(at), tables: [at] }));
  return ['per day', 'by country', 'this month'].map((how) => ({
    name: name.replace('dashboard', how),
    tables: reads,
  }));
}

/** A few tables fail, everything after them is blocked, and some others are late. */
function breakSome(nodes, edges, pick, random, failures) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const candidates = nodes.filter((n) => ['raw', 'staging', 'intermediate'].includes(n.stage));
  for (let i = 0; i < failures; i++) {
    const first = pick(candidates);
    first.status = 'failed';
    first.tests_failed = 1;
    first.tests_defined = first.tests_run = Math.max(first.tests_run, 3);
    first.history[6].state = 'error';
    const queue = [first.id];
    for (const id of queue)
      for (const e of edges)
        if (e.from === id && !queue.includes(e.to)) {
          queue.push(e.to);
          const next = byId.get(e.to);
          if (next.status === 'ok') next.status = 'blocked';
        }
  }
  for (const n of nodes)
    if (n.status === 'ok' && n.stage !== 'output' && random() < 0.045) n.status = 'stale';
}

const folder = new URL('../public/graphs/', import.meta.url);
const write = (path, content) => writeFileSync(new URL(path, folder), JSON.stringify(content));
for (const size of [130, 700]) {
  const name = `made-up-${size}`;
  const graph = makePlatform(size);
  const access = makeAccess(graph, randomFrom(size + 1));
  const { list, traces } = makeTraces(graph);
  const changes = makeChanges(graph, { traces, list }, randomFrom(size + 2));
  rmSync(new URL(name, folder), { recursive: true, force: true });
  mkdirSync(new URL(`${name}/traces`, folder), { recursive: true });
  write(`${name}.json`, graph);
  write(`${name}/traces.json`, list);
  write(`${name}/access.json`, access);
  write(`${name}/changes.json`, changes);
  for (const t of traces) write(`${name}/traces/${t.summary.id}.json`, t);
}
JSON.parse(readFileSync(new URL('index.json', folder), 'utf8')); // the list of platforms has to be readable
