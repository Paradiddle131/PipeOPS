import type { View } from '../graph/types.ts';
import { wordFor, type Rule } from '../graph/filter.ts';
import type { Change, Touch } from './types.ts';

/** What people call it: the number of its pull request, or the start of its commit. */
export const short = ({ number, commit, id }: Change) => (number ? `#${number}` : (commit ?? id).slice(0, 7));

/** Its title without a prefix such as `feat(sales):`. */
export function titleOf({ title }: Change): string {
  if (!title) return 'Also changes tables you may not see';
  const text = title.replace(/^\w+(\([^)]*\))?!?:\s+/, '');
  return text[0].toUpperCase() + text.slice(1);
}

/** The words for a rule. A change has a title that only the tables it is on know. */
export function sayRule(rule: Rule, all: View): string {
  if (rule.field !== 'change') return wordFor(rule);
  const change = changeOf(all, rule.value);
  return change ? `${short(change)} ${titleOf(change)}` : rule.value;
}

export function changeOf(all: View, id: string): Change | undefined {
  for (const t of all.tiles) for (const { change } of t.changes ?? []) if (change.id === id) return change;
}

const HOW: Record<Touch['how'], string> = {
  query: 'Its query changes',
  macro: 'A macro it uses changes',
  setting: 'A setting it uses changes',
  seed: 'Its rows change',
  load: 'The code that loads it changes',
  project: 'It is made from what the project says about itself',
  config: 'Only how it is built changes, not its data',
  new: 'It is new',
  removed: 'It is removed',
};
const FEW = 6;

/** What a change does to a table, in one or two lines. */
export function doing({ how, via, sure, columns }: Touch): string[] {
  const names = columns?.filter((c) => c !== '*') ?? [];
  const rows = columns?.includes('*');
  const rest = names.length - FEW;
  return [
    `${HOW[how]}${via ? `: ${via}` : ''}`,
    names.length ? `${names.slice(0, FEW).join(', ')}${rest > 0 ? ` and ${rest} more` : ''}` : '',
    rows && how !== 'new' && how !== 'removed'
      ? names.length
        ? 'It can have other rows'
        : 'All of it can be different'
      : '',
    sure === 'known' || how === 'load' ? '' : 'Its data may still stay the same',
  ].filter(Boolean);
}
