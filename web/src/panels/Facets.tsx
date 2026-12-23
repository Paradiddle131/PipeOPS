import { useMemo, useState } from 'react';
import { changeOf, iconOf, sayRule } from '../changes/words.ts';
import { asText, choices, FIELDS, type Choice, type Field, type Rule } from '../graph/filter.ts';
import type { View } from '../graph/types.ts';
import { Hint } from './Hint.tsx';
import { FIELD_ICON, FIELD_WORD } from './icons.ts';
import { plural } from './Tips.tsx';

/** Values on show before the rest folds away. */
const FEW = 8;
/** And fields, in two lines on a phone. */
const ASKED = 5;

interface Props {
  all: View;
  rules: Rule[];
  words: string;
  onRules: (rules: Rule[]) => void;
}

/** What tables have in common, to keep only those on the map: fields to open, or whatever fits the typed words. */
export function Facets({ all, rules, words, onRules }: Props) {
  const [open, setOpen] = useState<Field | null>(null);
  const [more, setMore] = useState(false);
  const [every, setEvery] = useState(false);
  const fields = useMemo(
    () =>
      FIELDS.filter((f) => f !== 'status' && f !== 'text')
        .map((field) => ({ field, list: choices(all, rules, field) }))
        .filter(({ list }) => list.length > 0),
    [all, rules],
  );
  // changes have too many titles to go through, but typing finds them and cards lead to them
  const listed = fields.filter(({ field }) => field !== 'change');
  const asked = every || listed.length <= ASKED + 1 ? listed : listed.slice(0, ASKED);
  const text = words.toLowerCase();
  const fits = useMemo((): Choice[] => {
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
  const list = text ? fits : (fields.find((f) => f.field === open)?.list ?? []);
  // the title of a change takes a line of its own, and values of a single table say little beside larger ones
  const large = list.filter((c) => (text ? c.rule.field !== 'change' : c.count > 1)).length;
  const few = text ? (large < list.length ? Math.max(1, large) : FEW) : large > 1 ? large : FEW;
  const shown = more ? list : list.slice(0, Math.min(FEW, few));

  const press = (rule: Rule) => {
    const same = (r: Rule) => r.field === rule.field && r.value === rule.value;
    onRules(rules.some(same) ? rules.filter((r) => !same(r)) : [...rules, rule]);
  };
  if (!fields.length && !list.length) return null;
  return (
    <div className="facets">
      {!text && (
        <div role="group" aria-label="Tell tables apart by">
          {asked.map(({ field, list }) => {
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
                  onClick={() => {
                    setOpen(open === field ? null : field);
                    setMore(false);
                  }}
                >
                  <Icon size={16} />
                  {FIELD_WORD[field]}
                </button>
              </Hint>
            );
          })}
          {listed.length > asked.length && (
            <Hint
              tip={listed
                .slice(ASKED)
                .map((f) => FIELD_WORD[f.field])
                .join(', ')}
            >
              <button className="chip" onClick={() => setEvery(true)}>
                +{listed.length - ASKED}
              </button>
            </Hint>
          )}
        </div>
      )}
      {shown.length > 0 && (
        <div role="group" aria-label="Show only tables with">
          {shown.map(({ rule, count }) => {
            const change = rule.field === 'change' ? changeOf(all, rule.value) : undefined;
            const Icon = change ? iconOf(change) : FIELD_ICON[rule.field];
            const word = rule.field === 'text' ? `“${rule.value}” in the name` : sayRule(rule, all);
            return (
              <Hint
                key={asText(rule)}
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
                  aria-pressed={rules.some((r) => r.field === rule.field && r.value === rule.value)}
                  onClick={() => press(rule)}
                >
                  <Icon size={16} />
                  <span className="unseen">Only </span>
                  <span>{word}</span> <small>{count.toLocaleString('en')}</small>
                </button>
              </Hint>
            );
          })}
          {list.length > shown.length && (
            <button className="chip" onClick={() => setMore(true)}>
              +{list.length - shown.length}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
