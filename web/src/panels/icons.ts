import {
  ArrowDown,
  ArrowUp,
  Box,
  CalendarX2,
  CircleCheck,
  CircleDashed,
  CircleQuestionMark,
  CircleSlash2,
  Clock,
  EyeOff,
  GitCommitHorizontal,
  Glasses,
  Hourglass,
  Layers,
  Lock,
  OctagonX,
  Shapes,
  Tag,
  TextCursorInput,
  TriangleAlert,
  User,
  type LucideIcon,
} from 'lucide-react';
import type { Field } from '../graph/filter.ts';
import { STATUS_LABEL, type Status, type Tile } from '../graph/types.ts';
import type { OddRows, Rows } from '../trace/types.ts';
import { holding, lacks, type Touch, wrongIn } from '../trace/carried.ts';
import { compared, lacking, oddly, warn } from '../trace/words.ts';

export const STATUS_ICON: Record<Status, LucideIcon> = {
  failed: OctagonX,
  blocked: Hourglass,
  stale: Clock,
  ok: CircleCheck,
  unknown: CircleDashed,
};

/** Fewer rows than usual, more, or none. */
export const oddIcon = (odd: Rows): LucideIcon =>
  ({ none: CircleSlash2, fewer: ArrowDown, more: ArrowUp })[compared(odd)];

/** What takes the place of "Healthy" on a table that ran well when something in it looks wrong. */
export function instead(status: Status, odd: OddRows | undefined, tile?: Tile) {
  if (status !== 'ok')
    return tile?.waits && status === tile.status
      ? {
          Icon: STATUS_ICON[status],
          text: `${STATUS_LABEL[status]} in ${tile.waits.in!.size} of ${tile.waits.of}`,
        }
      : undefined;
  if (tile?.gap) return { Icon: CalendarX2, text: lacking(tile.gap) };
  if (odd) return { Icon: oddIcon(odd), text: oddly(odd) };
  if (tile?.warnedTests) return { Icon: TriangleAlert, text: warn(tile) };
  const touch = tile && lacks(tile);
  return touch && { Icon: wrongIcon(touch), text: holding(touch) };
}

/** What is wrong with a table that ran well. */
export function wrongIcon(touch: Touch): LucideIcon {
  const { gap, odd } = wrongIn(touch);
  return gap ? CalendarX2 : odd ? oddIcon(odd) : TriangleAlert;
}

export const FIELD_ICON: Record<Field, LucideIcon> = {
  status: CircleCheck,
  domain: Shapes,
  owner: User,
  stage: Layers,
  kind: Box,
  level: Lock,
  tag: Tag,
  known: CircleQuestionMark,
  closed: EyeOff,
  reader: Glasses,
  change: GitCommitHorizontal,
  text: TextCursorInput,
};
export const FIELD_WORD: Record<Field, string> = {
  status: 'State',
  domain: 'Domain',
  owner: 'Owner',
  stage: 'Layer',
  kind: 'Kind',
  level: 'Label',
  tag: 'Tag',
  known: 'To check',
  closed: 'Closed to',
  reader: 'Read by',
  change: 'Changed by',
  text: 'Name',
};
