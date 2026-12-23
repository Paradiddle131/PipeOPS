import { Popover } from '@base-ui/react/popover';
import {
  ArrowDownWideNarrow,
  Clock,
  Coins,
  Database,
  Hammer,
  Hourglass,
  Layers,
  Lock,
  Share2,
  Shapes,
  Timer,
  TriangleAlert,
  User,
  type LucideIcon,
} from 'lucide-react';
import { GROUPS, type Group, type Sort } from '../graph/arrange.ts';
import { Hint } from './Hint.tsx';

interface Props {
  /** Null inside a domain, where there is nothing to group. */
  by: Group | null;
  sort: Sort | null;
  /** The orders that make sense for these tables. */
  sorts: Sort[];
  onBy: (by: Group) => void;
  onSort: (sort: Sort | null) => void;
}
type Choice = [icon: LucideIcon, word: string, tip: string];
const BY: Record<Group, Choice> = {
  domain: [Shapes, 'Domain', 'One lane for each domain'],
  owner: [User, 'Owner', 'One lane for each owner'],
  level: [Lock, 'Label', 'One lane for each label, such as confidential'],
  none: [Layers, 'Layer only', 'The whole platform as one set of tables'],
};
const SORT: Record<Sort | 'trouble', Choice> = {
  trouble: [TriangleAlert, 'Trouble', 'Failed and late first, then what most others read'],
  read: [Share2, 'Most read', 'What most others read from first'],
  slow: [Timer, 'Slowest', 'What took longest in its last good run first'],
  build: [Hammer, 'Build time', 'What took dbt the most time over all its runs first'],
  ask: [Hourglass, 'Query time', "What people's queries took the most time on first"],
  scan: [Coins, 'Billed', 'What BigQuery billed the most for first, to build and to read'],
  large: [Database, 'Largest', 'What holds most rows first'],
  old: [Clock, 'Oldest', 'What was filled longest ago first'],
};

/** What lanes stand for, and what comes first in them. */
export function Arrange({ by, sort, sorts, onBy, onSort }: Props) {
  const changed = !!sort || (!!by && by !== 'domain');
  const chip = ([Icon, word, tip]: Choice, on: boolean, press: () => void) => (
    <Hint key={word} tip={tip}>
      <button className="chip" aria-pressed={on} onClick={press}>
        <Icon size={16} />
        {word}
      </button>
    </Hint>
  );
  return (
    <Popover.Root>
      <Hint tip="Group and sort the tables">
        <Popover.Trigger className="pill square" aria-label="Group and sort" aria-pressed={changed}>
          <ArrowDownWideNarrow size={19} />
        </Popover.Trigger>
      </Hint>
      <Popover.Portal>
        <Popover.Positioner side="bottom" align="end" sideOffset={8} collisionPadding={8} className="over">
          <Popover.Popup className="arrange">
            <Popover.Title className="unseen">Group and sort</Popover.Title>
            {by && (
              <>
                <small>Group by</small>
                <div role="group" aria-label="Group by">
                  {GROUPS.map((g) => chip(BY[g], g === by, () => onBy(g)))}
                </div>
              </>
            )}
            <small>First in each group</small>
            <div role="group" aria-label="First in each group">
              {chip(SORT.trouble, !sort, () => onSort(null))}
              {sorts.map((s) => chip(SORT[s], s === sort, () => onSort(s)))}
            </div>
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
