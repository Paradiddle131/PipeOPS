import type { Place } from '../address.ts';
import { sayRule } from '../changes/words.ts';
import { fromText, saying } from '../graph/filter.ts';
import { STAGE_LABEL, STAGES, type View } from '../graph/types.ts';

const SORTED: Record<string, string> = {
  read: 'most read first',
  slow: 'slowest first',
  build: 'most build time first',
  ask: 'most query time first',
  scan: 'most billed first',
  large: 'largest first',
  old: 'oldest first',
};
const LANES: Record<string, string> = { owner: 'by owner', level: 'by label', none: 'by layer' };

/** What is on show in a few words, as a first idea for its name. Empty for the whole platform. */
export function nameFor(place: Place, all: View, run?: string): string {
  const [key, column] = (place.column ?? place.follow ?? place.table ?? '').split('|');
  const about = all.tiles[all.byKey.get(key) ?? -1]?.name;
  const other = place.follow && all.tiles[all.byKey.get(place.to ?? '') ?? -1]?.name;
  const rules = place.only.flatMap((r) => fromText(r) ?? []);
  const said = [
    about &&
      (column
        ? `${about}, ${column}`
        : other
          ? `Between ${about} and ${other}`
          : place.follow
            ? `Around ${about}`
            : about),
    run && place.run && `run of ${run}`,
    ...rules.map((r) => {
      const { text, struck } = saying(r);
      const said = r.field === 'change' ? sayRule(r, all) : text;
      return struck ? `not ${said}` : said;
    }),
    LANES[place.by ?? ''],
    SORTED[place.sort ?? ''],
    ...STAGES.filter((s) => place.fold?.split(',').includes(s)).map((s) => `${STAGE_LABEL[s]} folded`),
  ].filter(Boolean);
  const text = said.join(', ');
  return text && text[0].toUpperCase() + text.slice(1);
}
