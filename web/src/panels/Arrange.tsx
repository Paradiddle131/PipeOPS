import {
  Archive,
  ChevronDown,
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
import { useState, type ReactNode } from 'react';
import { sayRule } from '../changes/words.ts';
import { saying, type Rule } from '../graph/filter.ts';
import type { View } from '../graph/types.ts';
import { Fields } from './Facets.tsx';
import { type Group, type Sort } from '../graph/arrange.ts';
import { Hint } from './Hint.tsx';

interface Props {
  all: View;
  /** What tables have to be to stay on the map. */
  rules: Rule[];
  onRules: (rules: Rule[]) => void;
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

type Line = 'show' | 'group' | 'first';

/** Which tables are on the map, what lanes stand for and what comes first in them. Each says what it is now. */
export function Arrange({ all, rules, by, sort, groups, sorts, onRules, onBy, onSort }: Props) {
  /** A line that opens leaves the others as they are, so nothing moves under the pointer. */
  const [open, setOpen] = useState<Line[]>(['show']);
  const chip = ([Icon, word, tip]: Choice, on: boolean, press: () => void) => (
    <Hint key={word} tip={tip}>
      <button className="chip" aria-pressed={on} onClick={press}>
        <Icon size={16} />
        {word}
      </button>
    </Hint>
  );
  const line = (name: Line, word: string, now: string, inside: ReactNode) => (
    <section>
      <button
        className="line"
        aria-expanded={open.includes(name)}
        onClick={() => setOpen(open.includes(name) ? open.filter((l) => l !== name) : [...open, name])}
      >
        <small>{word}</small>
        <span>{now}</span>
        <ChevronDown size={16} />
      </button>
      {open.includes(name) && inside}
    </section>
  );
  const said = rules
    .filter((r) => r.field !== 'status')
    .map((r) =>
      saying(r).struck ? `not ${sayRule(r, all)}` : r.field === 'change' ? sayRule(r, all) : saying(r).text,
    );
  return (
    <>
      {line('show', 'Show', said.join(', ') || 'All tables', <Fields {...{ all, rules, onRules }} />)}
      {groups.length > 0 &&
        line(
          'group',
          'Group by',
          BY[by][1],
          <div role="group" aria-label="Group by">
            {groups.map((g) => chip(BY[g], g === by, () => onBy(g)))}
          </div>,
        )}
      {sorts.length > 0 &&
        line(
          'first',
          'First',
          SORT[sort ?? 'trouble'][1],
          <div role="group" aria-label="First in each group">
            {chip(SORT.trouble, !sort, () => onSort(null))}
            {sorts.map((s) => chip(SORT[s], s === sort, () => onSort(s)))}
          </div>,
        )}
    </>
  );
}
