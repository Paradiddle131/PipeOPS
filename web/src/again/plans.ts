import type { Tile, View } from '../graph/types.ts';
import { only } from '../graph/filter.ts';
import { said } from '../trace/words.ts';
import type { Plan, Redo } from './types.ts';

/** How a plan is called in the address: by the first thing it puts right. */
export const planId = ({ for: [{ problem, gap, rows }] }: Plan) =>
  problem ? `problem:${problem}` : gap ? `gap:${gap}` : `rows:${rows}`;
export const findPlan = (plans: Plan[], id: string | null) =>
  plans.find((p) => p.for.some((what) => id && planId({ ...p, for: [what] }) === id));

/** What would put this table right. What is wrong with it now comes before the days it lacks, then its rows. */
export const planFor = (plans: Plan[], { key, problem, gap, touched = [] }: Tile, id = problem?.id) =>
  plans.find((p) => id && p.for.some((what) => what.problem === id)) ??
  plans.find((p) => gap && p.for.some((what) => what.gap === gap.pipeline)) ??
  plans.find((p) =>
    p.for.some(({ rows }) => rows && [key, ...touched.map((t) => t.from.key)].includes(rows)),
  );

/** The tables that are written again and nothing else, each with the numbers of its steps. */
export function planView(all: View, { steps }: Plan): View {
  const turns = new Map<string, number[]>();
  steps.forEach(({ tables = [] }, i) => {
    for (const node of tables) turns.set(node, [...(turns.get(node) ?? []), i + 1]);
  });
  const view = only(all, (t) => turns.has(t.key));
  for (const t of view.tiles) Object.assign(t, { nth: turns.get(t.key)!.join(' '), why: undefined });
  return view;
}

const LENGTH = { hour: 3_600_000, day: 86_400_000, month: 31 * 86_400_000 };
/** The periods of a step in words: 21–24, 26–29 Nov. */
export function periodsOf({ periods = [], every = 'day' }: Redo): string {
  const found: number[][] = [];
  for (const at of periods.map((p) => Date.parse(p))) {
    const last = found.at(-1);
    if (last && at - last.at(-1)! < LENGTH[every] * 1.1) last[1] = at;
    else found.push([at]);
  }
  return said(every, found);
}

/** What someone has to do, in one line. */
export function doing(step: Redo): string {
  const when = periodsOf(step);
  const days = when && ` for ${when}`;
  return {
    again: `Run ${step.pipeline} again${days}`,
    fill: `Run ${step.pipeline}${days}, which never ran`,
    send: `Get the files${when && ` of ${when}`} that start ${step.pipeline}`,
    wait: `${step.pipeline} goes on by itself${days}`,
  }[step.how];
}

/** All of a step as one line for the shell: a line of its own would answer the question that the first one asks. */
export const command = ({ commands = [] }: Redo) => commands.join(' &&\n');
