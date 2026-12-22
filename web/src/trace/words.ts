import type { Run, State } from './types.ts';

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

export const RAN: Record<State, string> = {
  ok: 'passed',
  failed: 'failed',
  blocked: 'waited on a failure',
  skipped: 'was not meant to run',
  queued: 'has not started yet',
  running: 'is still running',
  unknown: 'did not say how it ended',
};
/** One line about a run. */
export const about = (r: Run) =>
  `${day(r.start)}, ${RAN[r.status]} ${r.status === 'running' ? 'for' : 'after'} ${took(r.end - r.start)}`;
