// Invents who read what on an invented platform, and gives a few tables a stricter label or one that is too weak.
const PEOPLE = ['ada', 'bo.lind', 'chen.wu', 'dina.k', 'emre', 'fay.moss', 'gus', 'hana.ito'].map(
  (name) => `${name}@shop.example`,
);
const HOUR = 3_600_000;
const COLUMNS = {
  customer: ['customer_id', 'email', 'country'],
  people: ['employee_id', 'full_name', 'salary'],
};
const PERSONAL = ['email', 'full_name', 'salary'];
const LEVELS = ['public', 'internal', 'confidential', 'secret'];

export function makeAccess(graph, random) {
  const { nodes, edges, generated_at } = graph;
  const now = Date.parse(generated_at);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const level = (n) => LEVELS.indexOf(n.sensitivity);
  nodes
    .filter((n) => n.sensitivity === 'confidential')
    .forEach((n, i) => {
      if (i % 5 === 2) n.sensitivity = n.sensitivity_inherited = 'secret';
    });
  let loose = 0;
  for (const { from, to } of edges) {
    const [before, after] = [byId.get(from), byId.get(to)];
    const [, column] = COLUMNS[before.domain] ?? [];
    if (!column || after.stage !== 'mart' || level(after) >= level(before) || random() > 0.4) continue;
    if (after.carries || loose++ > nodes.length / 40) continue;
    after.sensitivity_inherited = before.sensitivity;
    after.carries = [{ table: to, column, from: [from, column], level: before.sensitivity }];
  }
  const day = (at) => new Date(at).toISOString().slice(0, 10);
  const reads = nodes
    .filter((n, i) => ['mart', 'intermediate'].includes(n.stage) && i % 3) // the rest nobody asks anything
    .flatMap((n) => {
      const names = COLUMNS[n.domain] ?? ['id', 'amount', 'created_at'];
      return PEOPLE.filter(() => random() < (n.stage === 'mart' ? 0.3 : 0.08)).map((who) => {
        const last = now - random() ** 2 * 14 * 24 * HOUR;
        const first = last - random() * 5 * 24 * HOUR;
        const columns = names.filter(() => random() < 0.6);
        const personal = columns.filter((c) => PERSONAL.includes(c));
        return {
          who,
          table: n.id,
          columns,
          ...(personal.length && { personal }),
          days: { [day(first)]: 1 + Math.floor(random() * 9), [day(last)]: 1 + Math.floor(random() * 9) },
          first: new Date(first).toISOString(),
          last: new Date(last).toISOString(),
          through: [random() < 0.7 ? 'DBeaver' : 'psql'],
          ...(random() < 0.08 && { exported: 1 + Math.floor(random() * 3) }),
          ...(!columns.length && { refused: 1 }),
        };
      });
    });
  const queries = spend(graph, reads, random);
  const closed = LEVELS.slice(1, -1).map((to, i) => {
    const tables = nodes.filter((n) => level(n) > i + 1).map((n) => n.id);
    return [to, { tables, hidden: tables.filter((id) => byId.get(id).sensitivity === 'secret') }];
  });
  const given = nodes
    .filter((n) => n.stage === 'output' && COLUMNS[n.domain] && level(n) > 1)
    .map((n) => {
      const from = edges.find((e) => e.to === n.id).from;
      return { node: n.id, personal: [[from, COLUMNS[n.domain][1]]], to: [] };
    });
  const personal = Object.fromEntries(
    nodes
      .filter((n) => COLUMNS[n.domain] && ['raw', 'staging', 'intermediate', 'mart'].includes(n.stage))
      .filter((n, i) => i % 2 || reads.some((r) => r.table === n.id && r.personal))
      .map((n) => [n.id, COLUMNS[n.domain].filter((c) => PERSONAL.includes(c))]),
  );
  return {
    schema_version: '1',
    platform: graph.platform,
    generated_at,
    audience: 'secret',
    since: new Date(now - 19 * 24 * HOUR).toISOString(),
    until: generated_at,
    closed: Object.fromEntries(closed.filter(([, { tables }]) => tables.length)),
    given,
    personal,
    rights: allow(nodes, reads, level, generated_at),
    reads,
    queries,
    unclear: 0,
  };
}

/** What reading took, by query and by table, and which tables nobody reached. */
function spend({ nodes, edges, generated_at }, reads, random) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const queries = [];
  for (const { who, table, columns, days, last } of reads) {
    if (!columns.length) continue;
    const times = Object.values(days).reduce((a, b) => a + b, 0);
    const seconds = Math.round(times * random() ** 4 * 900) / 10;
    const sql = `select ${columns.join(', ')} from ${table} where created_at > ?`;
    queries.push({ sql, who: [who], tables: [table], times, seconds, last });
    const asked = (byId.get(table).asked ??= { runs: 0, seconds: 0 });
    asked.runs += times;
    asked.seconds = Math.round((asked.seconds + seconds) * 10) / 10;
  }
  const used = new Set([
    ...reads.map((r) => r.table),
    ...nodes.filter((n) => n.stage === 'output').map((n) => n.id),
  ]);
  for (const id of used) for (const e of edges) if (e.to === id) used.add(e.from);
  for (const n of nodes)
    if (!used.has(n.id) && n.stage !== 'source')
      n.unused_since = new Date(Date.parse(generated_at) - 19 * 24 * HOUR).toISOString();
  return queries.sort((a, b) => b.seconds - a.seconds).slice(0, 100);
}

/** Whoever read a table may, analysts may read what is not raw, and the data team reads it all. */
function allow(nodes, reads, level, asked_at) {
  const own = nodes.filter((n) => n.stage !== 'source' && n.stage !== 'output');
  const wide = own.filter((n) => n.stage !== 'raw').map((n) => n.id);
  const analysts = [...PEOPLE.slice(0, 3), 'ivo.berg@shop.example'];
  const given = analysts.map((who) => ({ who, by: ['analysts'], tables: wide }));
  for (const who of PEOPLE.slice(3)) {
    const tables = reads.filter((r) => r.who === who && !r.refused).map((r) => r.table);
    if (tables.length) given.push({ who, tables: [...new Set(tables)] });
  }
  const customers = own.filter((n) => n.domain === 'customer').map((n) => n.id);
  given.push({ who: 'crm-sync@shop.example', columns: ['customer_id', 'country'], tables: customers });
  const strict = own.filter((n) => level(n) > 2 && wide.includes(n.id));
  return {
    asked_at,
    everything: ['data-team@shop.example'],
    groups: ['data-team@shop.example'],
    given,
    above: strict.flatMap((n) => analysts.map((who) => [n.id, who])),
  };
}
