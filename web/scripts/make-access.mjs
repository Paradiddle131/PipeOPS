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
    .filter((n) => ['mart', 'intermediate'].includes(n.stage))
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
  return {
    schema_version: '1',
    platform: graph.platform,
    generated_at,
    audience: 'secret',
    since: new Date(now - 19 * 24 * HOUR).toISOString(),
    until: generated_at,
    closed: Object.fromEntries(closed.filter(([, { tables }]) => tables.length)),
    given,
    reads,
    unclear: 0,
  };
}
