import { X } from 'lucide-react';
import { asText, wordFor, type Rule } from '../graph/filter.ts';
import { Hint } from './Hint.tsx';
import { FIELD_ICON, FIELD_WORD } from './icons.ts';

interface Props {
  rules: Rule[];
  /** Tables that are left, out of how many. */
  count: number;
  of: number;
  onRules: (rules: Rule[]) => void;
}

/** Why the map is smaller than the platform. A press turns a rule around, the cross takes it away. */
export function Rules({ rules, count, of, onRules }: Props) {
  return (
    <div className="rules" role="group" aria-label={`Shows ${count} of ${of} tables`}>
      {rules.map((rule) => {
        const Icon = FIELD_ICON[rule.field];
        const word = wordFor(rule);
        const { not, ...only } = rule;
        const turned: Rule = not ? only : { ...only, not: true };
        return (
          <span className="pill rule" key={asText(rule)}>
            <Hint
              tip={
                <>
                  <b>
                    {FIELD_WORD[rule.field]} {not ? 'is not' : 'is'} {word}
                  </b>
                  <span>
                    {count.toLocaleString('en')} of {of.toLocaleString('en')} tables on the map
                  </span>
                  <small>{not ? 'Press to show only these' : 'Press to show all but these'}</small>
                </>
              }
            >
              <button
                aria-label={`${not ? 'All but' : 'Only'} ${word}`}
                onClick={() => onRules(rules.map((r) => (r === rule ? turned : r)))}
              >
                <Icon size={16} />
                {not ? <s>{word}</s> : <span>{word}</span>}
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
