import type { Place } from '../address.ts';
import { fromText, saying } from '../graph/filter.ts';
import type { View } from '../graph/types.ts';

const SORTED: Record<string, string> = {
  read: 'most read first',
  slow: 'slowest first',
  large: 'largest first',
  old: 'oldest first',
};
const LANES: Record<string, string> = { owner: 'by owner', level: 'by label', none: 'by layer' };

/** What is on show in a few words, as a first idea for its name. Empty for the whole platform. */
export function nameFor(place: Place, all: View, run?: string): string {
  const [key, column] = (place.column ?? place.follow ?? place.table ?? '').split('|');
  const about = all.tiles[all.byKey.get(key) ?? -1]?.name;
  const rules = place.only.flatMap((r) => fromText(r) ?? []);
  const said = [
    about && (column ? `${about}, ${column}` : place.follow ? `Around ${about}` : about),
    run && place.run && `run of ${run}`,
    place.domain,
    ...rules.map(saying).map(({ text, struck }) => (struck ? `not ${text}` : text)),
    LANES[place.by ?? ''],
    SORTED[place.sort ?? ''],
  ].filter(Boolean);
  const text = said.join(', ');
  return text && text[0].toUpperCase() + text.slice(1);
}
