import { STATUSES, type Status, type Tile } from '../graph/types.ts';
import type { Cause, Change, Gap, LateFile, Past, Problem, Rows, Run, Spent, State } from './types.ts';

/** 0.4 s, 48 s, 12 min 5 s, 3 h 20 min. */
export function took(ms: number): string {
  const seconds = ms / 1000;
  if (seconds < 9.95) return `${Math.max(0.1, Math.round(seconds * 10) / 10)} s`;
  if (seconds < 59.5) return `${Math.round(seconds)} s`;
  const whole = Math.round(seconds);
  const [h, m, s] = [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60];
  if (h) return m ? `${h} h ${m} min` : `${h} h`;
  return s ? `${m} min ${s} s` : `${m} min`;
}
/** The same in one number: 48 s, 12 min, 64 min, 3.3 h. */
export function brief(ms: number): string {
  const minutes = Math.round(ms / 60_000);
  return ms < 59_500 ? took(ms) : minutes < 100 ? `${minutes} min` : `${Math.round(minutes / 6) / 10} h`;
}

const DAY = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
});
const CLOCK = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
export const day = (ms: number) => DAY.format(ms).replace(',', '');
export const clock = (ms: number) => CLOCK.format(ms);

const HOUR = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit' });
/** 02:19, which is enough for something that is due within a day. */
export const hour = (at: string) => HOUR.format(Date.parse(at));
/** Since when a run that never came keeps it waiting, once that is more than a day. */
const long = ({ usual, missing }: LateFile) =>
  missing && Date.now() - Date.parse(usual) > 86_400_000 ? day(Date.parse(usual)) : undefined;
export const usually = (late: LateFile) => long(late) ?? hour(late.usual);
export const lateness = (late: LateFile) =>
  `${long(late) ? `Due since ${long(late)}` : `Usually there at ${hour(late.usual)}`}, ${comes(late)}`;
const comes = ({ expected, earliest }: LateFile) =>
  `${expected ? `now expected at ${hour(expected)}` : earliest ? `not before ${hour(earliest)}` : 'and will not come by itself'}`;

/** The same in a word or two, beside the hour it is usually there. */
export const due = ({ expected, earliest }: LateFile) =>
  expected ? hour(expected) : earliest ? `after ${hour(earliest)}` : 'not coming';

const DATE = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const MONTH = new Intl.DateTimeFormat('en-GB', { month: 'short', timeZone: 'UTC' });
const NUMBER = new Intl.DateTimeFormat('en-GB', { day: 'numeric', timeZone: 'UTC' });
const HOLES = 4;

/** The first and last of every stretch of periods that are not there, or the only one. */
export function stretches({ due, lacks }: Gap): number[][] {
  const found: number[][] = [];
  due.forEach((at, i) => {
    if (!lacks.has(at)) return;
    if (i && lacks.has(due[i - 1])) found.at(-1)![1] = at;
    else found.push([at]);
  });
  return found;
}
/** The same in words: 22–25, 27–30 Nov. */
export const holes = (gap: Gap, found = stretches(gap)) => said(gap.every, found);
export function said(every: Gap['every'], found: number[][]): string {
  const shown = found.slice(0, HOLES);
  const ends = shown.flat();
  const say = (at: number) => {
    if (every !== 'day') return every === 'month' ? MONTH.format(at) : day(at);
    const next = ends[ends.indexOf(at) + 1];
    // the month is said once for all days in it
    return next && MONTH.format(next) === MONTH.format(at) ? NUMBER.format(at) : DATE.format(at);
  };
  const more = found.length - shown.length;
  return shown.map((ends) => ends.map(say).join('–')).join(', ') + (more ? ` and ${more} more times` : '');
}
/** a, b, c, d, e and 3 more. */
export const fewOf = (names: string[], few = 5) =>
  names.length > few ? `${names.slice(0, few).join(', ')} and ${names.length - few} more` : names.join(', ');
/** 8 of 32 days missing. */
export const lacking = ({ every, due, lacks }: Gap) => `${lacks.size} of ${due.length} ${every}s missing`;

/** When it ran, or for which day, as many runs for different days can start at once. */
export const when = (r: Run) => (r.dataOf === undefined ? day(r.start) : `Data of ${DATE.format(r.dataOf)}`);

/** The same in as few letters as it takes. */
export const whenShort = (r: Run) => when(r).replace('Data of ', '');

/**
 * What matters in what a program says at length: the innermost cause, or what comes after the name of the model,
 * which is on the card already.
 */
export function gist(text: string): string {
  const inner = /.*Caused by \w+\(["']?(?:\w+\([^)]*\): )?(.+)/s.exec(text)?.[1].replace(/["']\)+$/, '');
  const said = inner ?? text.replace(/^[A-Z][\w ]* Error in \w+ \S+ \([^)]*\)\s*/, '');
  const [line] = said.split('\n');
  return line.length > 117 ? `${line.slice(0, 90).replace(/\s+\S*$/, '')}…` : line;
}

/** What of a reason is new after the one next to it. Nothing, when it is the same one again. */
export function unlike(text: string, last = ''): string {
  const [now, was] = [text.split(' '), last.split(' ')];
  let [start, end] = [0, 0];
  while (start < now.length && now[start] === was[start]) start++;
  while (end < now.length - start && now.at(-1 - end) === was.at(-1 - end)) end++;
  return start + end > now.length / 2 ? now.slice(start, now.length - end).join(' ') : text;
}

/** How sure the collector is about why a run failed. */
export const SURE: Record<Cause['sure'], string> = { known: '', likely: 'Likely: ', guess: 'A guess: ' };
/** What went wrong. As a guess it is only what was seen, so that needs no warning. */
export const wentWrong = ({ sure, text }: Pick<Cause, 'sure' | 'text'>) =>
  (sure === 'guess' ? '' : SURE[sure]) + text;
export const BY_HAND = 'Then stopped by hand';
export const UNKNOWN = 'What caused it is not known';

const YEAR_DAY = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' });
/** 22 Dec, which is enough beside what happened. */
export const dateOf = (at: string) => YEAR_DAY.format(Date.parse(at));
export const sinceShort = ({ times: [{ since }] }: Problem) => dateOf(since);
export const dueShort = ({ missing }: LateFile) => missing && dateOf(missing.due);

/** When what went wrong in a run was put right, if it was. */
export function fixed(problem: Problem | undefined, run: string): string | undefined {
  const over = problem?.times.find((t) => t.runs.includes(run))?.over;
  return over && `fixed ${day(Date.parse(over))}`;
}

/** How long a problem goes on, and whether it was there before. */
export function lasting({ times }: Problem): string {
  const [{ since, over, runs }] = times;
  const often = runs.length > 1 ? `, in ${runs.length} runs` : '';
  const again = times.length > 1 ? `. It happened ${times.length} times` : '';
  const [from, to] = [day(Date.parse(since)), over && day(Date.parse(over))];
  return `${to ? `From ${from} to ${to}` : `Since ${from}`}${often}${again}`;
}

const EXACT = new Intl.NumberFormat('en-GB');
/** 1.2K. */
export const SHORT = new Intl.NumberFormat('en-GB', { notation: 'compact', maximumFractionDigits: 1 });
/** What dbt's --empty and --sample leave. */
export const CUT = { empty: 'built without data', sample: 'built on a sample' };
/** 100 rows, usually 1,000. */
export function amount({ rows, usual, cut }: Rows, as = EXACT): string {
  if (cut) return usual ? `${CUT[cut]}, usually ${as.format(usual)} rows` : CUT[cut];
  const now = rows ? `${as.format(rows)} ${rows === 1 ? 'row' : 'rows'}` : 'no rows';
  return usual === undefined ? now : `${now}, usually ${as.format(usual)}`;
}

/** 8 rows then, 39 now. */
export const thenAndNow = ({ rows, usual, cut }: Rows) =>
  cut ? `${CUT[cut]} then` : `${amount({ rows })} then, ${EXACT.format(usual!)} now`;

/** Whether it holds none, fewer or more than it should. */
export const compared = ({ rows, usual = 0, cut }: Rows) =>
  cut === 'empty' || (!cut && !rows) ? 'none' : cut || rows! < usual ? 'fewer' : 'more';

/** The same without the numbers, in place of its state. */
export const oddly = (odd: Rows) =>
  odd.cut
    ? CUT[odd.cut].replace('b', 'B')
    : { none: 'Empty', fewer: 'Fewer rows', more: 'More rows' }[compared(odd)];

/** 2 of 14 tests warn. */
export const warn = ({ tests, warnedTests: warned }: Tile) =>
  `${warned} of ${tests} test${tests === 1 ? '' : 's'} warn${warned === 1 ? 's' : ''}`;

/** What looks wrong with a table that ran well, if anything does. */
export const looks = (tile: Tile) => {
  const { gap, odd, warnings, warnedTests, touched } = tile;
  const early = touched?.find((t) => t.first);
  return [
    gap && lacking(gap),
    odd && (odd.usual === undefined && !odd.cut ? 'empty' : amount(odd, SHORT)),
    warnedTests && (warnings?.[0].text ?? warn(tile)),
    early && `${early.from.name} ${early.was!.cut ? 'was' : 'had'} ${thenAndNow(early.was!)}`,
  ]
    .filter(Boolean)
    .join(', ');
};

/** The same, and what will keep its next run away. Its rows are fine until then. */
export const watch = (tile: Tile) =>
  [tile.late?.ahead && tile.late.text, looks(tile)].filter(Boolean).join(', ');

/** What the counts pick out: tables in a state, or those that ran well with something to look at. */
export type Picked = Status | 'look';
export const PICKS: Picked[] = [...STATUSES, 'look'];
export const isIn = (t: Tile, picks: ReadonlySet<Picked>) =>
  picks.has(t.status) || (picks.has('look') && !!watch(t));

/** What was not as usual, in a few words. */
export function unusual({ what, usual, now, text, sure }: Change): string | undefined {
  if (what === 'code') return 'Its code is not the one of the runs before';
  if (usual === undefined || now === undefined) return;
  if (what === 'slower') return `Usually takes ${took(usual * 1000)}`;
  if (what === 'growing') return `Grew from ${took(usual * 1000)} to ${took(now * 1000)} over the last runs`;
  if (what === 'queue' || what === 'event') return `Usually waits ${took(usual * 1000)}`;
  if (what === 'rows') return amount({ rows: now, usual });
  if (what === 'retry')
    return `Took ${now} tries, usually ${usual}${text ? `. ${SURE[sure ?? 'known']}${text}` : ''}`;
  return `Everything took ${now} times as long as usual`;
}

/** What the time of a run can go to. */
export const SPENT: Record<Spent['what'], { name: string; look: 'work' | 'aside' | 'waits' | 'lost' }> = {
  build: { name: 'Building tables', look: 'work' },
  load: { name: 'Loading data', look: 'work' },
  test: { name: 'Testing', look: 'work' },
  other: { name: 'Tasks without a table', look: 'aside' },
  start: { name: 'Containers starting', look: 'aside' },
  stop: { name: 'Containers stopping', look: 'aside' },
  beside: { name: 'Waiting while other steps ran', look: 'aside' },
  schedule: { name: 'Choosing the next step', look: 'waits' },
  queue: { name: 'Waiting for a free place', look: 'waits' },
  event: { name: 'Waiting for data', look: 'waits' },
  again: { name: 'Waiting to be tried again', look: 'waits' },
  retry: { name: 'Tries that failed', look: 'lost' },
};
export const RAN: Record<State, string> = {
  ok: 'passed',
  failed: 'failed',
  blocked: 'waited on a failure',
  skipped: 'did not run',
  queued: 'has not started yet',
  running: 'is still running',
  unknown: 'did not say how it ended',
};
/** Where the data in a table comes from, in one line. */
export const origin = ({ asOf, runs }: Past) =>
  `As of ${day(asOf)}, through ${runs === 1 ? 'one run' : `${runs} runs`}`;
/** Newer data that has not reached the table yet. */
export const missing = ({ node, behind }: Past) => {
  const { name, newer, at, node: reader } = behind!;
  return `Newer ${newer} came ${day(at)}, ${reader === node ? 'and is not in it yet' : `and ${name} has not read it yet`}`;
};
/** For how long it ran. What it waited for is no part of that: it says nothing about the pipeline. */
export const ran = (r: Run) => took(r.end - r.start - r.waited);
/** The same, and how long it waited when that was more than a moment. */
const lasted = (r: Run) =>
  r.waited > Math.max(5000, (r.end - r.start) / 10)
    ? `running ${ran(r)} and waiting ${brief(r.waited)}`
    : ran(r);
/** One line about a run. */
export const about = (r: Run) =>
  r.past
    ? `written ${day(r.end)}`
    : `${r.dataOf === undefined ? '' : `${when(r)}. Started `}${day(r.start)}, ${r.status === 'running' ? `has been running for ${took(r.end - r.start)}` : `${RAN[r.status]} after ${lasted(r)}`}`;
