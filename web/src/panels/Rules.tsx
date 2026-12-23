import { Popover } from '@base-ui/react/popover';
import { Check, ChevronDown, Eye, X } from 'lucide-react';
import { useState } from 'react';
import { sayRule } from '../changes/words.ts';
import { asText, choices, saying, type Field, type Rule } from '../graph/filter.ts';
import type { View } from '../graph/types.ts';
import { UNUSED } from '../graph/spent.ts';
import { Hint } from './Hint.tsx';
import { FIELD_ICON, FIELD_WORD } from './icons.ts';

interface Props {
  rules: Rule[];
  /** Tables that are left, out of how many. */
  count: number;
  of: number;
  all: View;
  /** What building those that are left took. */
  took: string | null;
  onRules: (rules: Rule[]) => void;
}

/** Values that have no list to choose from: any word, and changes, of which there are too many. */
const ALONE: Field[] = ['text', 'change'];
/** Values on show before the rest folds away. */
const FEW = 10;
/** So many are named on the button, the others are counted. */
const NAMED = 2;

/** Rules that say the same about one field are one button. */
function together(rules: Rule[]): Rule[][] {
  const groups: Rule[][] = [];
  for (const rule of rules) {
    const same = groups.find(
      ([r]) => r.field === rule.field && r.not === rule.not && !ALONE.includes(r.field),
    );
    if (same) same.push(rule);
    else groups.push([rule]);
  }
  return groups;
}

const turn = ({ not, ...rule }: Rule): Rule => (not ? rule : { ...rule, not: true });

function wordsFor(group: Rule[], all: View): string {
  const words = group.map((r) => (r.field === 'change' ? sayRule(r, all) : saying(r).text));
  const more = words.length - NAMED;
  return words.slice(0, NAMED).join(', ') + (more > 0 ? ` +${more}` : '');
}

interface ListProps {
  all: View;
  rules: Rule[];
  group: Rule[];
  onGroup: (group: Rule[]) => void;
}

/** Every value of one field. A tick means that it is on the map. */
function List({ all, rules, group, onGroup }: ListProps) {
  const [{ field, not }] = group;
  const list = choices(all, rules, field);
  const [more, setMore] = useState(false);
  const chosen = (value: string) => group.some((r) => r.value === value);
  // what was chosen when the list opened is in sight, and nothing moves after that
  const [first] = useState(() => new Set(group.map((r) => r.value)));
  const shown = more ? list : list.filter((c, i) => i < FEW || first.has(c.rule.value));
  const { struck } = saying(group[0]);
  return (
    <>
      <div role="group" aria-label={FIELD_WORD[field]}>
        {shown.map(({ rule, count }) => {
          const on = chosen(rule.value);
          return (
            <button
              key={rule.value}
              role="checkbox"
              aria-checked={on !== !!not}
              onClick={() =>
                onGroup(
                  on
                    ? group.filter((r) => r.value !== rule.value)
                    : [...group, { ...rule, ...(not && { not }) }],
                )
              }
            >
              <i>{on !== !!not && <Check size={16} />}</i>
              <span>{sayRule(rule, all)}</span>
              <small>{count.toLocaleString('en')}</small>
            </button>
          );
        })}
        {list.length > shown.length && (
          <button onClick={() => setMore(true)}>
            <i />+{list.length - shown.length} more
          </button>
        )}
      </div>
      <button className="chip" onClick={() => onGroup(group.map(turn))}>
        {field === 'closed' ? 'Turn around' : `${struck ? 'Only' : 'All but'} ${wordsFor(group, all)}`}
      </button>
    </>
  );
}

/** Why the map is smaller than the platform. A press opens what else to keep, the cross gives all of it back. */
export function Rules({ rules, count, of, all, took, onRules }: Props) {
  const groups = together(rules);
  return (
    <div className="rules" role="group" aria-label={`Shows ${count} of ${of} tables`}>
      {groups.map((group, at) => {
        const [rule] = group;
        const { field, not, value } = rule;
        const alone = ALONE.includes(field);
        const Icon = field === 'closed' && not ? Eye : FIELD_ICON[field];
        const { struck } = saying(rule);
        const word = wordsFor(group, all);
        const cost = group.length === 1 && field === 'known' && value === UNUSED && !not && took;
        const onGroup = (next: Rule[]) => onRules(groups.flatMap((g) => (g === group ? next : g)));
        // stays the same when it is turned around, so that its list stays open
        const key = alone
          ? asText({ field, value })
          : `${field} ${groups.findIndex(([r]) => r.field === field) === at}`;
        const inside = (
          <>
            <Icon size={16} />
            <span className="unseen">{struck ? 'All but ' : 'Only '}</span>
            {struck ? <s>{word}</s> : <span>{word}</span>}
            {cost && <small> {cost}</small>}
            {!alone && <ChevronDown size={14} />}
          </>
        );
        return (
          <Popover.Root key={key}>
            <span className="pill rule">
              <Hint
                tip={
                  <>
                    <b>
                      {field !== 'closed' && `${FIELD_WORD[field]}${struck ? ', all but' : ''}: `}
                      {group.map((r) => (field === 'change' ? sayRule(r, all) : saying(r).text)).join(', ')}
                    </b>
                    <span>
                      {count.toLocaleString('en')} of {of.toLocaleString('en')} tables on the map
                    </span>
                    {took && <span>Building them took {took}</span>}
                    <small>
                      {!alone
                        ? 'Press to choose more or others'
                        : not
                          ? 'Press to show only these'
                          : 'Press to show all but these'}
                    </small>
                  </>
                }
              >
                {alone ? (
                  <button onClick={() => onGroup(group.map(turn))}>{inside}</button>
                ) : (
                  <Popover.Trigger>{inside}</Popover.Trigger>
                )}
              </Hint>
              <Hint tip="Show the rest again">
                <button aria-label={`Drop ${word}`} onClick={() => onGroup([])}>
                  <X size={16} />
                </button>
              </Hint>
            </span>
            <Popover.Portal>
              <Popover.Positioner
                side="bottom"
                align="start"
                sideOffset={5}
                collisionPadding={8}
                className="over"
              >
                <Popover.Popup className="arrange several">
                  <Popover.Title className="unseen">{FIELD_WORD[field]}</Popover.Title>
                  <List {...{ all, rules, group, onGroup }} />
                </Popover.Popup>
              </Popover.Positioner>
            </Popover.Portal>
          </Popover.Root>
        );
      })}
    </div>
  );
}
