import { Eye, X } from 'lucide-react';
import { sayRule } from '../changes/words.ts';
import { asText, saying, type Rule } from '../graph/filter.ts';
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

/** Why the map is smaller than the platform. A press turns a rule around, the cross takes it away. */
export function Rules({ rules, count, of, all, took, onRules }: Props) {
  return (
    <div className="rules" role="group" aria-label={`Shows ${count} of ${of} tables`}>
      {rules.map((rule) => {
        const Icon = rule.field === 'closed' && rule.not ? Eye : FIELD_ICON[rule.field];
        const { text, struck } = saying(rule);
        const word = rule.field === 'change' ? sayRule(rule, all) : text;
        const { not, ...only } = rule;
        const cost = rule.field === 'known' && rule.value === UNUSED && !not && took;
        const turned: Rule = not ? only : { ...only, not: true };
        return (
          <span className="pill rule" key={asText(rule)}>
            <Hint
              tip={
                <>
                  <b>
                    {rule.field !== 'closed' && `${FIELD_WORD[rule.field]}${struck ? ', all but' : ''}: `}
                    {word}
                  </b>
                  <span>
                    {count.toLocaleString('en')} of {of.toLocaleString('en')} tables on the map
                  </span>
                  {took && <span>Building them took {took}</span>}
                  <small>{not ? 'Press to show only these' : 'Press to show all but these'}</small>
                </>
              }
            >
              <button
                aria-label={`${struck ? 'All but' : 'Only'} ${word}${cost ? ` ${cost}` : ''}`}
                onClick={() => onRules(rules.map((r) => (r === rule ? turned : r)))}
              >
                <Icon size={16} />
                {struck ? <s>{word}</s> : <span>{word}</span>}
                {cost && <small>{cost}</small>}
              </button>
            </Hint>
            <Hint tip="Show the rest again">
              <button aria-label={`Drop ${word}`} onClick={() => onRules(rules.filter((r) => r !== rule))}>
                <X size={16} />
              </button>
            </Hint>
          </span>
        );
      })}
    </div>
  );
}
