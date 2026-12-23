import { GitCommitHorizontal, GitPullRequest, GitPullRequestDraft } from 'lucide-react';
import { fewOf } from '../trace/words.ts';
import type { View } from '../graph/types.ts';
import { wordFor, type Rule } from '../graph/filter.ts';
import type { Run } from '../trace/types.ts';
import { day } from '../trace/words.ts';
import type { Change, Changed, Touch } from './types.ts';

/** What people call it: the number of its pull request, or the start of its commit. */
export const short = ({ number, commit, id }: Change) => (number ? `#${number}` : (commit ?? id).slice(0, 7));

export const iconOf = ({ state, draft }: Change) =>
  state === 'merged' ? GitCommitHorizontal : draft ? GitPullRequestDraft : GitPullRequest;

/** When it landed, or that it has not. */
export const stateOf = ({ state, draft, at }: Change) =>
  state === 'merged'
    ? `Merged ${day(Date.parse(at))}`
    : `${draft ? 'Draft' : 'Open'}, last changed ${day(Date.parse(at))}`;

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
  return find(
    all.tiles.flatMap((t) => t.changes?.map((c) => c.change) ?? []),
    id,
  );
}

/** Once it is merged a pull request has the id of its commit, but links to it stay good. */
const find = (changes: Change[], id: string) =>
  changes.find((c) => c.id === id) ?? changes.find((c) => c.number && id === `pull-${c.number}`);

/** Rules from an address, without those on a change that is not on this map. `gone` when there was one. */
export function settle(rules: Rule[], changes: Change[]): { rules: Rule[]; gone: boolean } {
  const left = rules.flatMap((rule) => {
    if (rule.field !== 'change') return rule;
    const change = find(changes, rule.value);
    return change ? { ...rule, value: change.id } : [];
  });
  return { rules: left, gone: left.length < rules.length };
}

/** Which runs of a table were the first with a change that can alter its data, or that is `blamed` for a failure. */
export function firstWith(node: string, changes: Changed[] = [], runs: Run[], blamed: string[] = []) {
  const first = new Map<string, Change[]>();
  const oldest = runs.filter((r) => r.visits.get(node)?.start !== undefined).reverse();
  for (const { change, touch } of changes) {
    const alters = (touch && touch.how !== 'config') || blamed.includes(change.id);
    if (!alters || !change.first_run) continue;
    const since = Date.parse(change.first_run.at);
    const run = oldest.find((r) => r.id === change.first_run!.trace || r.visits.get(node)!.start! >= since);
    if (run) first.set(run.id, [...(first.get(run.id) ?? []), change]);
  }
  return first;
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

/** What a change does to a table, in one or two lines. */
export function doing({ how, via, sure, columns }: Touch): string[] {
  const names = columns?.filter((c) => c !== '*') ?? [];
  const rows = columns?.includes('*');
  return [
    `${HOW[how]}${via ? `: ${via}` : ''}`,
    fewOf(names, 6),
    rows && how !== 'new' && how !== 'removed'
      ? names.length
        ? 'It can have other rows'
        : 'All of it can be different'
      : '',
    sure === 'known' || how === 'load' ? '' : 'Its data may still stay the same',
  ].filter(Boolean);
}
