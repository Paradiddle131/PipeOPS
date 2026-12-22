import { CircleCheck, CircleDashed, Clock, Hourglass, OctagonX, type LucideIcon } from 'lucide-react';
import type { Status } from '../graph/types.ts';

export const STATUS_ICON: Record<Status, LucideIcon> = {
  failed: OctagonX,
  blocked: Hourglass,
  stale: Clock,
  ok: CircleCheck,
  unknown: CircleDashed,
};
