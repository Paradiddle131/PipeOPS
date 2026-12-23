import {
  Archive,
  CodeXml,
  Coins,
  Database,
  Hammer,
  Lock,
  Share2,
  Shapes,
  Timer,
  TriangleAlert,
  User,
  type LucideIcon,
} from 'lucide-react';
import { type Group, type Sort } from '../graph/arrange.ts';
import { Hint } from './Hint.tsx';

interface Props {
  by: Group;
  sort: Sort | null;
  /** The ways to group and to order that tell these tables apart. */
  groups: Group[];
  sorts: Sort[];
  onBy: (by: Group) => void;
  onSort: (sort: Sort | null) => void;
}
type Choice = [icon: LucideIcon, word: string, tip: string];
const BY: Record<Group, Choice> = {
  domain: [Shapes, 'Domain', 'One lane for each domain'],
  owner: [User, 'Owner', 'One lane for each owner'],
  level: [Lock, 'Label', 'One lane for each label, such as confidential'],
};
const SORT: Record<Sort | 'trouble', Choice> = {
  trouble: [TriangleAlert, 'Trouble', 'Failed and late first, then what most others read'],
  read: [Share2, 'Most read', 'What most others read from first'],
  slow: [Timer, 'Slowest', 'What took longest in its last good run first'],
  build: [Hammer, 'Build time', 'What took dbt the most time over all its runs first'],
  ask: [CodeXml, 'Query time', "What people's queries took the most time on first"],
  scan: [Coins, 'Billed', 'What BigQuery billed the most for first, to build and to read'],
  large: [Database, 'Largest', 'What holds most rows first'],
  old: [Archive, 'Oldest', 'What was filled longest ago first'],
};

/** What lanes stand for, and what comes first in them. */
export function Arrange({ by, sort, groups, sorts, onBy, onSort }: Props) {
  const chip = ([Icon, word, tip]: Choice, on: boolean, press: () => void) => (
    <Hint key={word} tip={tip}>
      <button className="chip" aria-pressed={on} onClick={press}>
        <Icon size={16} />
        {word}
      </button>
    </Hint>
  );
  return (
    <>
      {groups.length > 0 && (
        <>
          <small>Group by</small>
          <div role="group" aria-label="Group by">
            {groups.map((g) => chip(BY[g], g === by, () => onBy(g)))}
          </div>
        </>
      )}
      {sorts.length > 0 && (
        <>
          <small>First in each group</small>
          <div role="group" aria-label="First in each group">
            {chip(SORT.trouble, !sort, () => onSort(null))}
            {sorts.map((s) => chip(SORT[s], s === sort, () => onSort(s)))}
          </div>
        </>
      )}
    </>
  );
}
