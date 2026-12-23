import { STAGE_LABEL, STATUS_LABEL, type Tile } from '../graph/types.ts';
import { markOf, type OnMap } from '../trace/paint.ts';
import type { Problem, Trace } from '../trace/types.ts';
import { wentWrong } from '../trace/words.ts';
import { plural } from './Tips.tsx';

interface About {
  /** The tables that up and down lead through. */
  near: Tile[] | null;
  onMap: OnMap | null;
  trace: Trace | null | undefined;
  problems: ReadonlyMap<string, Problem>;
}

/** What someone who can't see the map hears about the table they came to. Null stands for a tile without a card. */
export function aloud(tile: Tile, about: About | null): string {
  const said = [tile.name, STAGE_LABEL[tile.stage]];
  if (!about) return said.join(', ');
  const { near, onMap, trace, problems } = about;
  const mark = onMap && markOf(onMap, tile);
  const cause = onMap && trace?.causes.find((c) => c.node === tile.key);
  const problem = onMap ? problems.get(cause?.problem ?? '') : tile.problem;
  const wrong = cause || (onMap ? null : problem);
  said.push(mark?.absent ? 'Not in this run' : STATUS_LABEL[mark?.status ?? tile.status]);
  if (wrong) said.push(wentWrong(wrong));
  if (problem?.held_up.length && !problem.held_up.includes(tile.key))
    said.push(`${plural(problem.held_up.length, 'table')} waiting for it`);
  said.push(`reads from ${tile.fed}`, `read by ${tile.feeds}`);
  if (near && near.length > 1) said.push(`${near.indexOf(tile) + 1} of ${near.length} beside each other`);
  return said.join(', ');
}
