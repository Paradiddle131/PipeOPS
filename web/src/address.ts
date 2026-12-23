import { useCallback, useEffect, useRef, useState } from 'react';

/** What is on screen, kept in the address, so any view can be shared and the browser's back button works. */
export type As = 'map' | 'time' | 'both';

export interface Place {
  graph: string;
  table: string | null;
  /** The table whose steps before and after it are on show. */
  follow: string | null;
  /** The other end, when only what lies between the two is on show. */
  to: string | null;
  before: number;
  after: number;
  /** The open run, and how it is shown: on the map, along time, or both, one above the other. */
  run: string | null;
  as: As;
  /** A run by its pipeline and by what Airflow calls it, until it is found among the runs. Without the second it is
   * the pipeline's last run. */
  dag: string | null;
  dagRun: string | null;
  /** The column whose way is on show, as `table|column`, or one number that was followed. */
  column: string | null;
  value: string | null;
  /** What to run again, by the problem or the gap that it puts right. */
  again: string | null;
  /** All runs at a glance. */
  runs: boolean;
  /** Which tables are on show, one rule each, as `graph/filter.ts` writes them. */
  only: string[];
  /** What lanes stand for and what comes first in them, when that is not the usual. */
  by: string | null;
  sort: string | null;
  /** What the map says about its tables, when that is not what this device usually shows. */
  show: string | null;
  /** Layers that are folded away, with commas between them. */
  fold: string | null;
}

/** A link through a sign-in comes with a `?`, because what is after a `#` gets lost on the way. */
export const throughSignIn = (href: string) => href.replace('#', '?');
if (!location.hash && /[?&](graph|dag)=/.test(location.search))
  history.replaceState(history.state, '', `${location.pathname}#${location.search.slice(1)}`);

function read(): Place {
  const q = new URLSearchParams(location.hash.slice(1));
  const follow = q.get('follow');
  // a domain had a view of its own once
  const domain = q.get('domain');
  const steps = (name: string) => Math.max(0, Math.min(50, Number(q.get(name) ?? 2) || 0));
  return {
    graph: q.get('graph') ?? '',
    table: q.get('table'),
    follow: follow === '1' ? q.get('table') : follow,
    to: follow ? q.get('to') : null,
    before: steps('before'),
    after: steps('after'),
    run: q.get('run'),
    as: !q.has('run') ? 'map' : q.has('both') ? 'both' : q.has('time') ? 'time' : 'map',
    dag: q.get('dag'),
    dagRun: q.get('dag_run'),
    column: q.get('column'),
    value: q.get('value'),
    again: q.get('again'),
    runs: q.has('runs'),
    only: [...(domain ? [`domain:${domain}`] : []), ...q.getAll('only')],
    by: q.get('by'),
    sort: q.get('sort'),
    fold: q.get('fold'),
    show: q.get('show'),
  };
}

function write(p: Place): string {
  const q = new URLSearchParams();
  if (p.graph) q.set('graph', p.graph);
  if (p.table) q.set('table', p.table);
  if (p.follow) {
    q.set('follow', p.follow);
    if (p.to) q.set('to', p.to);
    q.set('before', String(p.before));
    q.set('after', String(p.after));
  }
  if (p.run) q.set('run', p.run);
  if (p.run && p.as !== 'map') q.set(p.as, '1');
  if (p.dag) q.set('dag', p.dag);
  if (p.dag && p.dagRun) q.set('dag_run', p.dagRun);
  if (p.column) q.set('column', p.column);
  if (p.value) q.set('value', p.value);
  if (p.again) q.set('again', p.again);
  if (p.runs) q.set('runs', '1');
  if (p.by) q.set('by', p.by);
  if (p.sort) q.set('sort', p.sort);
  if (p.fold) q.set('fold', p.fold);
  if (p.show !== null) q.set('show', p.show);
  for (const rule of p.only) q.append('only', rule);
  return `#${q}`;
}

const depth = () => (history.state as { depth?: number } | null)?.depth ?? 0;

export function usePlace() {
  const [place, setPlace] = useState(read);
  /** What has to happen to a place before it is written down. */
  const cover = useRef((place: Place) => place);
  useEffect(() => {
    const sync = () => setPlace(read());
    addEventListener('popstate', sync);
    return () => removeEventListener('popstate', sync);
  }, []);
  /**
   * `deeper` adds a step to go back to. Without it the current step is replaced. The other end of a way goes with the
   * one that was followed.
   */
  const go = useCallback((change: Partial<Place>, deeper = false) => {
    // who goes elsewhere no longer waits for a run
    const found = Object.keys(change).some((key) => key !== 'show') && { dag: null, dagRun: null };
    const next = { ...read(), ...found, ...('follow' in change && { to: null }), ...change };
    if (deeper) history.pushState({ depth: depth() + 1 }, '', write(cover.current(next)));
    else history.replaceState({ depth: depth() }, '', write(cover.current(next)));
    setPlace(next);
  }, []);
  const back = useCallback(() => {
    if (depth() > 0) return history.back();
    const now = read();
    if (now.runs) go({ runs: false });
    else if (now.again) go({ again: null });
    else if (now.column || now.value) go({ column: null, value: null, table: null });
    else if (now.follow && now.as === 'map') go(now.to ? { to: null } : { follow: null });
    else if (now.run) go({ run: null, as: 'map' });
    else go({ table: null, only: now.only.filter((rule) => !rule.startsWith('change:')) });
  }, [go]);
  return { place, go, back, cover };
}
