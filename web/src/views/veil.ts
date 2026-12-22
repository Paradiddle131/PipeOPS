import type { Place } from '../address.ts';
import { fromText, passes, wordFor, type Rule } from '../graph/filter.ts';
import type { Tile, View } from '../graph/types.ts';

/**
 * An address travels to people who may see less. In it, a secret table is a code that only a map with that table can
 * read. Someone who already guesses the name can check the guess, so it is a curtain and not a lock.
 */
const MARK = '~';
function code(text: string): string {
  let [a, b] = [0xdeadbeef, 0x41c6ce57];
  for (const letter of text) {
    a = Math.imul(a ^ letter.codePointAt(0)!, 2654435761);
    b = Math.imul(b ^ letter.codePointAt(0)!, 1597334677);
  }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
  return MARK + (4294967296 * (2097151 & b) + (a >>> 0)).toString(36);
}

/** The rule of the collector: a label someone gave counts, and without one, what the table is built from. */
export const isSecret = ({ node }: Tile) =>
  (node?.sensitivity === 'unclassified' ? node.sensitivity_inherited : node?.sensitivity) === 'secret';

/** A table, or `table|column`, or a run of `of:table@run`. */
const PLACES = ['table', 'follow', 'column', 'run'] as const;
const split = (text: string) => /^(of:)?([^|]*?)(@[^@|]*)?(?:\|(.*))?$/s.exec(text)?.slice(1) ?? [];

export interface Veil {
  hide: (place: Place) => Place;
  find: (place: Place) => Place;
}

export function veil(all: View): Veil {
  const codes = new Map(all.tiles.map((t) => [code(t.key), t]));
  const each = (place: Place, turn: (table: string, column?: string) => [string, string?]): Place => {
    const next = { ...place };
    for (const field of PLACES) {
      const text = place[field];
      if (!text || (field === 'run' && !text.startsWith('of:'))) continue;
      const [of = '', table = '', run = '', column] = split(text);
      const [there, part] = turn(table, column);
      next[field] = `${of}${there}${run}${part === undefined ? '' : `|${part}`}`;
    }
    return next;
  };
  return {
    hide: (place) =>
      each(place, (table, column) => {
        const t = all.tiles[all.byKey.get(table) ?? -1];
        return t && isSecret(t) ? [code(table), column && code(column)] : [table, column];
      }),
    find: (place) =>
      each(place, (table, column) => {
        const t = codes.get(table);
        const found = column?.startsWith(MARK) && t?.node?.columns?.find((c) => code(c.name) === column);
        return [t?.key ?? table, found ? found.name : column];
      }),
  };
}

/** Points at something that is not on this map. Why not, and what it is called, is not for this map to say. */
export function isLost(place: Place, all: View): boolean {
  return [place.table, place.follow, place.column].some((text) => {
    if (!text || /^(more\||step#)/.test(text)) return false;
    return !all.byKey.has(split(text)[1] ?? '');
  });
}

/** Words in the address that say something about secret tables and nothing else. No code can stand for those. */
export function tells(place: Place, all: View): string[] {
  const rules: Rule[] = place.only.flatMap((r) => fromText(r) ?? []);
  if (place.domain) rules.push({ field: 'domain', value: place.domain });
  return rules.flatMap((rule) => {
    const found = all.tiles.filter((t) => passes(t, [{ ...rule, not: undefined }]));
    return found.length && found.every(isSecret) ? wordFor(rule) : [];
  });
}
