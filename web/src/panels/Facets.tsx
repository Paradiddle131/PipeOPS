import { useMemo, useState } from 'react';
import { changeOf, iconOf, sayRule } from '../changes/words.ts';
import { asText, choices, FIELDS, type Choice, type Field, type Rule } from '../graph/filter.ts';
import type { View } from '../graph/types.ts';
import { Hint } from './Hint.tsx';
import { FIELD_ICON, FIELD_WORD } from './icons.ts';
import { plural } from './Tips.tsx';

/** Values on show before the rest folds away. */
const FEW = 8;

interface Props {
  all: View;
  rules: Rule[];
  onRules: (rules: Rule[]) => void;
}

/** One of the values, which shows only the tables that have it, or gives the rest back. */
function Value({ all, rules, choice, plain, onRules }: Props & { choice: Choice; plain?: boolean }) {
  const { rule, count } = choice;
  const change = rule.field === 'change' ? changeOf(all, rule.value) : undefined;
  const Icon = change ? iconOf(change) : FIELD_ICON[rule.field];
  const word = rule.field === 'text' ? `“${rule.value}” in the name` : sayRule(rule, all);
  const same = (r: Rule) => r.field === rule.field && r.value === rule.value;
  const on = rules.some(same);
  return (
    <Hint
      tip={
        <>
          <b>{word}</b>
          <span>{FIELD_WORD[rule.field]}</span>
          <small>Shows only {count === 1 ? 'this one' : `these ${plural(count, 'table')}`}</small>
        </>
      }
    >
      <button
        className="chip"
        aria-pressed={on}
        onClick={() => onRules(on ? rules.filter((r) => !same(r)) : [...rules, rule])}
      >
        {!plain && <Icon size={16} />}
        <span className="unseen">Only </span>
        <span>{word}</span> <small>{count.toLocaleString('en')}</small>
      </button>
    </Hint>
  );
}

/** Values, the first few of them until someone asks for the rest. */
function Values({ list, few, ...props }: Props & { list: Choice[]; few: number; plain?: boolean }) {
  const [more, setMore] = useState(false);
  const shown = more ? list : list.slice(0, few);
  if (!shown.length) return null;
  return (
    <div role="group" aria-label="Show only tables with">
      {shown.map((choice) => (
        <Value key={asText(choice.rule)} {...props} choice={choice} />
      ))}
      {list.length > shown.length && (
        <button className="chip" onClick={() => setMore(true)}>
          +{list.length - shown.length}
        </button>
      )}
    </div>
  );
}

const choicesIn = (all: View, rules: Rule[]) =>
  FIELDS.filter((f) => f !== 'status' && f !== 'text')
    .map((field) => ({ field, list: choices(all, rules, field) }))
    .filter(({ list }) => list.length > 0);

/** What tables have in common, to keep only those on the map: one field after another to open. */
export function Fields(props: Props) {
  const { all, rules } = props;
  const [open, setOpen] = useState<Field | null>(null);
  // changes have too many titles to go through, but typing finds them and cards lead to them
  const fields = useMemo(() => choicesIn(all, rules).filter((f) => f.field !== 'change'), [all, rules]);
  const list = fields.find((f) => f.field === open)?.list ?? [];
  // values of a single table say little beside larger ones
  const large = list.filter((c) => c.count > 1).length;
  return (
    <>
      <div role="group" aria-label="Tell tables apart by">
        {fields.map(({ field, list }) => {
          const Icon = FIELD_ICON[field];
          return (
            <Hint
              key={field}
              tip={
                <>
                  <b>{FIELD_WORD[field]}</b>
                  <span>
                    {list
                      .slice(0, 4)
                      .map((c) => sayRule(c.rule, all))
                      .join(', ')}
                    {list.length > 4 && ` and ${list.length - 4} more`}
                  </span>
                </>
              }
            >
              <button
                className="chip"
                aria-expanded={open === field}
                onClick={() => setOpen(open === field ? null : field)}
              >
                <Icon size={16} />
                {FIELD_WORD[field]}
              </button>
            </Hint>
          );
        })}
      </div>
      <Values key={open} plain {...props} list={list} few={Math.min(FEW, large > 1 ? large : FEW)} />
    </>
  );
}

/** The same, for whatever fits the typed words. */
export function Fits({ words, ...props }: Props & { words: string }) {
  const { all, rules } = props;
  const fields = useMemo(() => choicesIn(all, rules), [all, rules]);
  const text = words.toLowerCase();
  const list = useMemo((): Choice[] => {
    if (!text) return [];
    const named = all.tiles.filter((t) => t.name.toLowerCase().includes(text)).length;
    const same = fields.flatMap(({ list }) =>
      list.filter(({ rule }) => sayRule(rule, all).toLowerCase().includes(text)),
    );
    const [changes, others] = [true, false].map((on) =>
      same.filter((c) => (c.rule.field === 'change') === on),
    );
    return [
      ...others,
      ...(named ? [{ rule: { field: 'text' as const, value: words }, count: named }] : []),
      ...changes,
    ];
  }, [fields, all, text]);
  // the title of a change takes a line of its own
  const changes = list.filter((c) => c.rule.field === 'change').length;
  const few = changes ? Math.max(1, Math.min(FEW, list.length - changes)) : FEW;
  if (!list.length) return null;
  return (
    <div className="facets">
      <Values key={text} {...props} list={list} few={few} />
    </div>
  );
}
