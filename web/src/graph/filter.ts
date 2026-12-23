import { lacks } from '../trace/carried.ts';
import { CUT } from '../trace/words.ts';
import { connect } from './load.ts';
import { isUnused, UNUSED } from './spent.ts';
import { STAGE_LABEL, STATUS_LABEL, type Link, type Tile, type View } from './types.ts';

/** What tables can be told apart by. `text` is any word in the name, `known` what is missing or wrong about it. */
export const FIELDS = [
  'status',
  'domain',
  'owner',
  'stage',
  'kind',
  'level',
  'tag',
  'known',
  'closed',
  'reader',
  'change',
  'text',
] as const;
export type Field = (typeof FIELDS)[number];
export interface Rule {
  field: Field;
  value: string;
  /** Everything but this. */
  not?: true;
}

/** Of these there is a picture of who did and who may. */
export const PERSONAL = 'personal data';
export const OPEN = 'open to more than its label';
const HARM = [PERSONAL, OPEN, 'shows more than its label'];
const words = (text: string) => text.replace(/[_-]+/g, ' ');
export const capital = (text: string) => text[0].toUpperCase() + text.slice(1);

/** A label someone gave is their decision. Without one, a table is as strict as what it is built from. */
export const labelOf = ({ node: n }: Tile) =>
  n!.sensitivity === 'unclassified' ? n!.sensitivity_inherited : n!.sensitivity;

/** Whom to ask for a table that is closed to whoever looks. */
export const closedLine = ({ node }: Tile) => (node?.owner ? `Closed, ask ${node.owner}` : 'Closed to you');

/** What "to look at" counts, by its reason. */
const looks = (t: Tile) => [
  t.gap && `${t.gap.every}s missing`,
  t.odd && (t.odd.cut ? CUT[t.odd.cut] : t.odd.rows ? 'unusual number of rows' : 'empty'),
  t.warnedTests && 'a test warns',
];

/** The values of one table in one field. */
export function valuesOf(t: Tile, field: Field): string[] {
  const n = t.node;
  if (field === 'status') return [t.status];
  if (field === 'domain') return [t.domain];
  if (field === 'stage') return [t.stage];
  if (field === 'kind') return [t.kind];
  if (field === 'owner') return n?.owner ? [n.owner] : [];
  if (field === 'level') return n ? [labelOf(t)] : [];
  if (field === 'closed') return t.access?.closed.map((c) => c.to) ?? [];
  if (field === 'reader') return t.access?.reads.map((r) => r.who) ?? [];
  if (field === 'change') return t.changes?.map((c) => c.change.id) ?? [];
  if (field === 'tag') return n?.tags ?? [];
  if (field === 'known')
    return [
      (t.access?.gives.length || (t.stage !== 'output' && t.access?.personal.length)) && PERSONAL,
      t.access?.may?.some((m) => m.above) && OPEN,
      n?.carries && HARM[2],
      ...looks(t),
      lacks(t) && 'built on data that looks wrong',
      n?.columns?.some((c) => c.unwatched) && 'gaps nobody would notice',
      n?.stand_in && 'partly made up',
      n?.source_unknown && 'source not known',
      isUnused(n) ? UNUSED : n?.reader_unknown && 'no known reader',
      !n?.owner && 'no owner',
      // what is withheld is not missing
      !n?.restricted && !n?.description && 'no description',
      !n?.restricted && t.stage !== 'source' && t.stage !== 'output' && !t.tests && 'no tests',
    ].filter((v): v is string => !!v);
  return [];
}

export function wordFor({ field, value }: Rule): string {
  if (field === 'status') return STATUS_LABEL[value as Tile['status']] ?? value;
  if (field === 'stage') return STAGE_LABEL[value as Tile['stage']] ?? value;
  if (field === 'known') return capital(value);
  return field === 'text' || field === 'owner' || field === 'reader' ? value : capital(words(value));
}

/** A rule as it reads on its own, and whether it has to be struck out to say the opposite. */
export function saying(rule: Rule): { text: string; struck: boolean } {
  const word = wordFor(rule);
  if (rule.field === 'closed')
    return { text: `${rule.not ? 'Open' : 'Closed'} to ${word.toLowerCase()}`, struck: false };
  return { text: word, struck: !!rule.not };
}

const has = (t: Tile, { field, value }: Rule) =>
  field === 'text'
    ? // as the finder reads it: "net sales" is in daily_net_sales
      value
        .toLowerCase()
        .split(/\s+/)
        .every((word) => t.name.toLowerCase().includes(word))
    : valuesOf(t, field).includes(value);

/** Values of one field add up; fields and words narrow each other down. */
export function passes(t: Tile, rules: readonly Rule[]): boolean {
  if (rules.some((r) => r.not && has(t, r))) return false;
  const wanted = rules.filter((r) => !r.not);
  return wanted.every(
    (r) => has(t, r) || (r.field !== 'text' && wanted.some((o) => o.field === r.field && has(t, o))),
  );
}

/** A rule as it is in the address: `owner:Sales team`, `-kind:view`, `:orders` for a word. */
export const asText = (r: Rule) => `${r.not ? '-' : ''}${r.field === 'text' ? '' : r.field}:${r.value}`;
export function fromText(text: string): Rule | null {
  const [, not, field, value] = /^(-?)(\w*):(.+)$/s.exec(text) ?? [];
  const known = FIELDS.find((f) => f === (field || 'text'));
  return known && value ? { field: known, value, ...(not && { not: true as const }) } : null;
}

export interface Choice {
  rule: Rule;
  count: number;
}

/** Tags that only repeat the name of a domain or a layer. */
function echoes(all: View): Set<string> {
  const named = all.tiles.flatMap((t) => [t.domain, STAGE_LABEL[t.stage]]);
  const names = new Set(named.map((n) => words(n).toLowerCase()));
  const tags = all.tiles.flatMap((t) => t.node?.tags ?? []);
  return new Set(tags.filter((tag) => names.has(words(tag).toLowerCase())));
}

/**
 * Every value that tells the tables apart which the other fields leave, with their number, the largest first. Without
 * those that say what a domain, a layer or a count at the top says already, unless someone asked for them.
 */
export function choices(all: View, rules: readonly Rule[], field: Field): Choice[] {
  const others = rules.filter((r) => r.field !== field);
  const left = all.tiles.filter((t) => passes(t, others));
  const counts = new Map<string, number>();
  for (const t of left) for (const v of valuesOf(t, field)) counts.set(v, (counts.get(v) ?? 0) + 1);
  // what can harm someone comes before what is only untidy
  const rank = (value: string) => Number(field === 'known' && !HARM.includes(value));
  const newest = new Map<string, string>();
  if (field === 'change')
    for (const t of left) for (const { change } of t.changes ?? []) newest.set(change.id, change.at);
  const order = [...newest].sort((a, b) => b[1].localeCompare(a[1])).map(([id]) => id);
  const said =
    field === 'tag' ? echoes(all) : new Set<unknown>(field === 'known' ? all.tiles.flatMap(looks) : []);
  const newer = (c: Choice) => order.indexOf(c.rule.value);
  return [...counts]
    .filter(
      ([value, count]) =>
        (count < left.length && !said.has(value)) ||
        rules.some((r) => r.field === field && r.value === value),
    )
    .map(([value, count]) => ({ rule: { field, value }, count }))
    .sort(
      (a, b) =>
        newer(a) - newer(b) ||
        rank(a.rule.value) - rank(b.rule.value) ||
        b.count - a.count ||
        a.rule.value.localeCompare(b.rule.value),
    );
}

/** Rules about labels put the locks on the map, where they would only be in the way of what is wrong today. */
export const asksForLocks = (rules: readonly Rule[]) =>
  rules.some((r) => r.field === 'level' || r.field === 'closed' || HARM.includes(r.value));

/** Someone who asks for a domain or an owner also wants to know what it is made from. */
const isHome = (r: Rule) => !r.not && (r.field === 'domain' || r.field === 'owner');

/**
 * The tables that pass, and for one domain or owner also, as guests, the others that feed those directly. With more
 * than one, the lanes of all guests would push away what someone compares.
 */
export function narrow(all: View, rules: readonly Rule[]): View {
  if (!rules.length) return all;
  const own = new Set(all.tiles.filter((t) => passes(t, rules)));
  const others = rules.filter((r) => !isHome(r));
  const feeds =
    others.length === rules.length - 1 ? [...own].flatMap((t) => t.in.map((i) => all.tiles[i])) : [];
  const guests = new Set(feeds.filter((t) => !own.has(t) && passes(t, others)));
  const view = only(all, (t) => own.has(t) || guests.has(t));
  if (!guests.size) return view;
  const tiles = view.tiles.map((t) => ({
    ...{ ...t, guest: guests.has(all.tiles[all.byKey.get(t.key)!]) },
    ...{ in: [], out: [] },
  }));
  // how a guest is reached is not what someone asked for
  const links = view.links.filter((l) => !l.through || !(tiles[l.from].guest || tiles[l.to].guest));
  return connect(
    view.kind,
    tiles,
    links.map((l, index) => ({ ...l, index })),
  );
}

/** Only some tables, and as guests the sources they were loaded from. What runs past others is not on it. */
export function runOnly(all: View, own: ReadonlySet<string>): View {
  const feeds = all.tiles.filter((t) => own.has(t.key)).flatMap((t) => t.in.map((i) => all.tiles[i]));
  const guests = new Set(feeds.filter((t) => t.stage === 'source' && !own.has(t.key)).map((t) => t.key));
  const { kind, tiles, links } = only(all, (t) => own.has(t.key) || guests.has(t.key));
  return connect(
    kind,
    tiles.map((t) => ({ ...t, guest: guests.has(t.key), in: [], out: [] })),
    links.filter((l) => !l.through).map((l, index) => ({ ...l, index })),
  );
}

/** Only the tables that stay. A path through tables that are left out is one link that says so. */
export function only(all: View, stays: (t: Tile) => boolean): View {
  const at = new Map<number, number>();
  for (const t of all.tiles) if (stays(t)) at.set(t.index, at.size);
  const out = new Map<number, Link[]>();
  for (const l of all.links) {
    const known = out.get(l.from);
    if (known) known.push(l);
    else out.set(l.from, [l]);
  }
  const links: Link[] = [];
  for (const [start, from] of at) {
    const direct = new Set<number>();
    for (const l of out.get(start) ?? []) {
      const to = at.get(l.to);
      if (to === undefined) continue;
      direct.add(l.to);
      links.push({ ...l, index: links.length, from, to });
    }
    const seen = new Set<number>();
    const ends = new Map<number, Link>();
    const stack = (out.get(start) ?? []).filter((l) => !at.has(l.to));
    while (stack.length) {
      const l = stack.pop()!;
      if (seen.has(l.to)) continue;
      seen.add(l.to);
      for (const next of out.get(l.to) ?? [])
        if (!at.has(next.to)) stack.push(next);
        else if (!direct.has(next.to)) ends.set(next.to, next);
    }
    for (const [end, l] of ends)
      links.push({ ...l, index: links.length, from, to: at.get(end)!, width: 2, count: 1, through: true });
  }
  const tiles = [...at].map(([i, index]) => ({ ...all.tiles[i], index, in: [], out: [] }));
  return connect(all.kind, tiles, links);
}
