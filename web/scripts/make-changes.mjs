// Invents what changed the code of an invented platform, open pull requests included, and which change broke a run.
const HOUR = 3_600_000;
const DONE = [
  'Round amounts to two decimals',
  'Count each customer once a day',
  'Leave out test orders',
  'Add the country to every row',
  'Use the time zone of the shop',
  'Read the new export format',
  'Keep cancelled orders',
  'Rename id to match the source',
];
const OPEN = [
  'Drop the old currency column',
  'Take discounts out of revenue',
  'Load every hour instead of daily',
  'Split names into first and last',
];
const COLUMNS = ['amount', 'currency', 'country', 'created_at', 'customer_id'];

export function makeChanges(graph, { traces, list: { problems } }, random) {
  const { nodes, edges, generated_at } = graph;
  const now = Date.parse(generated_at);
  const pick = (list) => list[Math.floor(random() * list.length)];
  const own = nodes.filter((n) => ['raw', 'staging', 'intermediate', 'mart'].includes(n.stage));
  const after = (start) => {
    const found = [...start];
    for (const id of found)
      for (const e of edges) if (e.from === id && !found.includes(e.to)) found.push(e.to);
    return found.slice(start.length);
  };
  const hex = () => Array.from({ length: 40 }, () => Math.floor(random() * 16).toString(16)).join('');
  let number = 100 + Math.floor(random() * 300);
  const change = (title, at, first) => {
    const near = own.filter((n) => n.domain === first.domain && n.stage === first.stage && n !== first);
    const touched = [first, ...near.slice(0, Math.floor(random() ** 2 * 4))];
    const commit = hex();
    return {
      id: commit.slice(0, 12),
      state: 'merged',
      title,
      number: number++,
      commit,
      at: new Date(at).toISOString(),
      checks: { state: 'ok', ran: 3, failed: [] },
      touches: touched.map((n) => ({
        node: n.id,
        how: n.stage === 'raw' ? 'load' : pick(['query', 'query', 'macro']),
        sure: 'known',
        columns: [pick(COLUMNS), ...(random() < 0.3 ? ['*'] : [])],
      })),
      reaches: after(touched.map((n) => n.id)),
    };
  };
  const landed = DONE.map((title, i) => change(title, now - (DONE.length - i) * 41 * HOUR, pick(own)));
  landed.at(-1).not_yet = true;
  // the first thing that still goes wrong has a change behind it
  const problem = problems.find((p) => !p.times[0].over && nodes.some((n) => n.id === p.began[0]));
  if (problem) {
    const node = nodes.find((n) => n.id === problem.began[0]);
    const { since, runs } = problem.times[0];
    const broke = change('Divide the margin by revenue', Date.parse(since) - 5 * HOUR, node);
    broke.touches = [{ node: node.id, how: 'query', sure: 'known', columns: ['margin'] }];
    broke.reaches = after([node.id]);
    broke.first_run = { trace: runs.at(-1), at: since, sure: 'known' };
    landed.push(broke);
    const why = { text: `The code of ${node.name} changed, and that broke it`, sure: 'likely' };
    Object.assign(problem, why, { kind: 'code', changes: [broke.id] });
    for (const { analysis, summary } of traces)
      for (const cause of analysis.causes ?? []) {
        if (cause.problem !== problem.id || !runs.includes(summary.id)) continue;
        Object.assign(cause, why, { kind: 'code', changes: [broke.id] });
        if (summary.cause.problem === problem.id) Object.assign(summary.cause, why);
      }
  }
  const open = OPEN.map((title, i) => {
    const found = change(
      title,
      now - (OPEN.length - i) * 5 * HOUR,
      pick(own.filter((n) => n.stage !== 'mart')),
    );
    return { ...found, id: `pull-${found.number}`, state: 'open' };
  });
  open[1].checks = { state: 'failed', ran: 3, failed: ['tests'] };
  open[2].draft = true;
  const [seed] = open[3].touches;
  open[3].adds = [
    { name: 'customer_names', stage: 'intermediate', reads: [seed.node] },
    { name: 'customer_titles', stage: 'mart', reads: [], after: ['customer_names'] },
  ];
  const dropped = open.at(0);
  const from = dropped.touches[0];
  from.columns = ['currency'];
  dropped.breaks = edges
    .filter((e) => e.from === from.node)
    .slice(0, 2)
    .map((e) => ({ node: e.to, from: from.node, column: 'currency' }));
  const readers = dropped.breaks.map((b) => b.node);
  dropped.columns = [{ node: from.node, column: 'currency', is: 'gone', readers }];
  const [first, second = first] = open[3].touches;
  open[3].columns = [
    { node: first.node, column: 'name', is: 'renamed', to: 'full_name', readers: [] },
    { node: first.node, column: 'first_name', is: 'new' },
    { node: second.node, column: 'last_name', is: 'new', grows: 'fails' },
  ];
  const changes = [...landed, ...open].sort((a, b) => b.at.localeCompare(a.at));
  return { schema_version: '1', platform: graph.platform, generated_at, audience: 'secret', changes };
}
