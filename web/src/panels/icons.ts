import {
  ArrowDown,
  ArrowUp,
  Box,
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
  User,
  type LucideIcon,
} from 'lucide-react';
import type { Field } from '../graph/filter.ts';
import type { Status } from '../graph/types.ts';
import type { OddRows } from '../trace/types.ts';

export const STATUS_ICON: Record<Status, LucideIcon> = {
  failed: OctagonX,
  blocked: Hourglass,
  stale: Clock,
  ok: CircleCheck,
  unknown: CircleDashed,
};

/** Fewer rows than usual, more, or none. */
export const oddIcon = ({ rows, usual = 0 }: OddRows): LucideIcon =>
  !rows ? CircleSlash2 : rows < usual ? ArrowDown : ArrowUp;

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
