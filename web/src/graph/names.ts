import type { GraphNode, Tile } from './types.ts';

/** dbt's usual names for its layers, with the domain that often comes after them. */
const USUAL = /^(raw|src|stg|int|fct|dim|mart)_/;
const DOMAIN = /^[a-z\d]+(_[a-z\d]+)*?__(?=\w)/i;
const FIRST = /^([a-z]{2,})_(?=\w)/i;

/** Whether this is a short way to write that word, as `brz` is for `bronze`. */
function stands(short: string, word: string): boolean {
  let at = 0;
  for (const letter of word.toLowerCase()) if (letter === short[at]) at++;
  return short[0] === word[0]?.toLowerCase() && at === short.length;
}

/** In this many domains, a word tells nothing about any of them. */
const MANY = 3;

/** What more than half of these names start with, up to the first underscore. */
function common(names: string[], fits: (first: string) => boolean): string | undefined {
  const count = new Map<string, number>();
  for (const name of names) {
    const first = FIRST.exec(name)?.[0].toLowerCase();
    if (first) count.set(first, (count.get(first) ?? 0) + 1);
  }
  return [...count].find(([first, many]) => many > names.length / 2 && fits(first))?.[0];
}

/**
 * The names of tables without what the column they are in says already: `stg_sales__orders` is `orders`. What a platform
 * calls its own layers by, such as `brz_`, goes where most tables of the main layer in a column start with it. Another
 * layer in the same column keeps its letters, because nothing else says which one it is. What most of a layer starts
 * with in domain after domain goes too, and within fewer domains only where there is little room.
 */
export function shortNames(nodes: GraphNode[]): Map<string, Pick<Tile, 'label' | 'shared'>> {
  const layers = new Map<string, GraphNode[]>();
  for (const n of nodes) {
    const key = `${n.stage}|${n.layer ?? ''}`;
    layers.set(key, [...(layers.get(key) ?? []), n]);
  }
  const most = new Map<string, number>();
  for (const { length, 0: n } of layers.values()) most.set(n.stage, Math.max(length, most.get(n.stage) ?? 0));

  const short = new Map<string, Pick<Tile, 'label' | 'shared'>>();
  for (const list of layers.values()) {
    const { stage, layer } = list[0];
    const says = (first: string) => [layer, stage].some((word) => word && stands(first.slice(0, -1), word));
    const own = list.length === most.get(stage) ? common(list.map((n) => n.name), says) : undefined; // prettier-ignore
    const labels = list.map(({ name }) => {
      const start = own && name.toLowerCase().startsWith(own) ? own : USUAL.exec(name)?.[0];
      return (start && name.slice(start.length).replace(DOMAIN, '')) || name;
    });
    const shared = list.length > 2 ? common(labels, (first) => !says(first)) : undefined;
    const starting = list.filter((_, i) => shared && labels[i].toLowerCase().startsWith(shared));
    const everywhere = new Set(starting.map((n) => n.domain)).size >= MANY;
    list.forEach((n, i) => {
      const [label, rest] = [labels[i], shared && labels[i].slice(shared.length)];
      const starts = rest && label.toLowerCase().startsWith(shared!) && !labels.includes(rest);
      short.set(
        n.id,
        everywhere && starts ? { label: rest } : { label, shared: starts ? shared : undefined },
      );
    });
  }
  return short;
}

/** What the map leaves out of the start of a name. */
export const givenOf = ({ name, label }: Pick<Tile, 'name' | 'label'>): string =>
  label && name.endsWith(label) ? name.slice(0, -label.length) : '';

/** Its label where names have little room. */
export const briefOf = ({ label, shared }: Pick<Tile, 'label' | 'shared'>): string =>
  shared && label.toLowerCase().startsWith(shared) ? label.slice(shared.length) : label;
