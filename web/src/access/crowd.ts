import type { Tile } from '../graph/types.ts';
import type { May, Read } from './types.ts';

/** What someone did with a table, or could do. `unsure` is one whose personal columns can be closed to them. */
export type Did = 'took' | 'saw' | 'refused' | 'may' | 'unsure';
export interface Mark {
  did: Did;
  read?: Read;
  may?: May;
}
export interface Person {
  who: string;
  group?: true;
  saw: number;
  may: number;
}
export interface Crowd {
  /** Who saw most comes first, and so does what most saw. */
  people: Person[];
  rows: { tile: Tile; marks: Map<string, Mark> }[];
  /** May read all there is, and did not read any of these. */
  everything: string[];
}

const reaches = ({ columns }: May, wanted: string[]) => !columns || wanted.some((c) => columns.includes(c));

/** What someone did with the personal columns of a table, or for `loose` with a table that is closed to them. */
function markOf(tile: Tile, who: string, loose: boolean): Mark | null {
  const { reads, may = [], personal } = tile.access!;
  const read = reads.find((r) => r.who === who);
  const rights = may.filter((m) => m.who === who && (loose ? m.above : reaches(m, personal)));
  const right = rights.find((m) => !m.everything) ?? rights[0];
  if (loose && !right) return null;
  const about = { ...(read && { read }), ...(right && { may: right }) };
  if (loose ? read?.columns.length : read?.personal)
    return { did: read!.exported || read!.copied_to ? 'took' : 'saw', ...about };
  if (right)
    return { did: !loose && personal.every((c) => right.unsure?.includes(c)) ? 'unsure' : 'may', ...about };
  return read?.refused ? { did: 'refused', ...about } : null;
}

/** Everyone who saw something of these tables, or may, and what of each. */
export function crowdOf(tiles: Tile[], loose = false): Crowd {
  const people = new Map<string, Person>();
  const everything = new Set<string>();
  const rows = tiles.flatMap((tile) => {
    if (!tile.access || tile.stage === 'output' || (!loose && !tile.access.personal.length)) return [];
    const { reads, may = [] } = tile.access;
    const marks = new Map<string, Mark>();
    for (const { who, group } of [...may, ...reads.map((r): May => ({ who: r.who }))]) {
      const mark = marks.has(who) ? null : markOf(tile, who, loose);
      if (!mark) continue;
      const saw = mark.did === 'saw' || mark.did === 'took';
      if (mark.may?.everything && !saw) {
        everything.add(who);
        continue;
      }
      marks.set(who, mark);
      const person = people.get(who) ?? { who, saw: 0, may: 0, ...(group && { group }) };
      people.set(who, { ...person, saw: person.saw + Number(saw), may: person.may + Number(!saw) });
    }
    return [{ tile, marks }];
  });
  for (const who of people.keys()) everything.delete(who);
  const seen = ({ marks }: (typeof rows)[number]) =>
    [...marks.values()].filter((m) => m.did === 'saw' || m.did === 'took').length;
  rows.sort((a, b) => seen(b) - seen(a) || b.marks.size - a.marks.size);
  return {
    people: [...people.values()].sort((a, b) => b.saw - a.saw || b.may - a.may || a.who.localeCompare(b.who)),
    rows,
    everything: [...everything],
  };
}
