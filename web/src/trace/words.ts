import type { Cause, Change, LateFile, Past, Run, State } from './types.ts';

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
export const lateness = ({ usual, expected, earliest }: LateFile) =>
  `Usually there at ${hour(usual)}, ${expected ? `now expected at ${hour(expected)}` : earliest ? `not before ${hour(earliest)}` : 'and will not come by itself'}`;

const DATE = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
/** When it ran, or for which day, as many runs for different days can start at once. */
export const when = (r: Run) => (r.dataOf === undefined ? day(r.start) : `Data of ${DATE.format(r.dataOf)}`);

/** How sure the collector is about why a run failed. */
export const SURE: Record<Cause['sure'], string> = { known: '', likely: 'Likely: ', guess: 'A guess: ' };

/** What was not as usual, in a few words. */
export function unusual({ what, usual, now }: Change): string | undefined {
  if (what === 'code') return 'Its code is not the one of the runs before';
  if (usual === undefined || now === undefined) return;
  if (what === 'slower') return `Usually takes ${took(usual * 1000)}`;
  if (what === 'growing') return `Grew from ${took(usual * 1000)} to ${took(now * 1000)} over the last runs`;
  if (what === 'queue' || what === 'event') return `Usually waits ${took(usual * 1000)}`;
  if (what === 'rows') return `${now.toLocaleString('en-GB')} rows, usually ${usual.toLocaleString('en-GB')}`;
  if (what === 'retry') return `Took ${now} tries, usually ${usual}`;
  return `Everything took ${now} times as long as usual`;
}

export const RAN: Record<State, string> = {
  ok: 'passed',
  failed: 'failed',
  blocked: 'waited on a failure',
  skipped: 'was not needed',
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
/** One line about a run. */
export const about = (r: Run) =>
  r.past
    ? `written ${day(r.end)}`
    : `${r.dataOf === undefined ? '' : `${when(r)}. Started `}${day(r.start)}, ${RAN[r.status]} ${r.status === 'running' ? 'for' : 'after'} ${took(r.end - r.start)}`;
