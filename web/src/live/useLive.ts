import { useEffect, useRef, useState } from 'react';

/** What `pipeops live` writes every few seconds. */
export interface LiveFile {
  at: string;
  /** The last moment all of it is known for. It stays behind when Airflow is silent. */
  until: string;
  /** Seconds between two looks. */
  every: number;
  /** Changes with what a file says. */
  files: Partial<Record<'graph' | 'traces' | 'columns' | 'values' | 'access' | 'changes', string>>;
  sources: Heard[];
}
export interface Heard {
  name: string;
  heard?: string;
  problem?: string;
}
/** The first time takes longest, and until then the map lacks what it will say. */
export const reading = (s: Heard) => !s.heard && !s.problem;
export const said = (s: Heard) => (reading(s) ? `Reading ${s.name}` : `${s.name} silent`);

export interface Live {
  files: LiveFile['files'];
  until: number;
  /** What says nothing yet, or no longer says anything, the first one to notice in front. */
  silent: Heard[];
  /** The sign-in is over, or no longer opens this canvas. */
  shut?: true;
}

const LOOK = 2000;
/** While the page is behind another one, only the title of its tab can say something. */
const HIDDEN = 30_000;
/** Times change every few seconds, and the picture of a run that is going does not have to. */
const TICK = 15_000;

async function read(path: string, version?: string) {
  const answer = await fetch(version ? `${path}?v=${version}` : path);
  if (!answer.ok) throw new Error(`${path} could not be read.`);
  return answer.json();
}

/** Calls back with a file now, and in a live graph also tries again until it can be read. */
export function load<T>(path: string, version: string | undefined, done: (file: T | null) => void) {
  let timer = 0;
  let current = true;
  const ask = () =>
    read(path, version).then(
      (file) => current && done(file),
      () => {
        if (!current) return;
        if (version) timer = window.setTimeout(ask, LOOK);
        else done(null);
      },
    );
  void ask();
  return () => {
    current = false;
    clearTimeout(timer);
  };
}

/** Follows a graph that somebody's `pipeops live` keeps up to date. Null for one that is a picture of one moment. */
export function useLive(graph: string | undefined) {
  const [live, setLive] = useState<(Live & { graph: string }) | null>(null);
  /** What was said last. It changes with every look, so it is only there to be asked. */
  const last = useRef<LiveFile | null>(null);
  useEffect(() => {
    if (!graph) return;
    let timer = 0;
    let said = '';
    let same = 0;
    let stopped = false;
    last.current = null;
    async function look() {
      clearTimeout(timer);
      let shut = false;
      const next: LiveFile | null = await fetch(`./graphs/${encodeURIComponent(graph!)}/live.json`, {
        cache: 'no-cache',
        // without these, a sign-in service sends its page instead of a no
        headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
      })
        .then((answer) => {
          shut = answer.status === 401 || answer.status === 403;
          return answer.ok ? answer.json() : null;
        })
        .catch(() => null);
      if (stopped) return;
      // one look that fails is a hiccup, also when looks are far apart
      same = next && next.at !== last.current?.at ? 0 : same + (document.hidden ? HIDDEN / 2 : LOOK);
      last.current = next ?? last.current;
      if (last.current) {
        const { files, sources, at, every } = last.current;
        const silent = sources.filter((s) => s.problem || !s.heard);
        // clocks of two machines can differ, so this counts looks that brought nothing
        if (same > Math.max(20_000, every * 4000))
          silent.unshift({ name: 'PipeOPS', heard: at, problem: 'Nothing here is kept up to date' });
        const until = Date.parse(last.current.until);
        const now = JSON.stringify([shut, files, silent.map((s) => [s.name, s.problem])]);
        const changed = now !== said;
        said = now;
        setLive((was) =>
          was && !changed && was.graph === graph && Math.abs(until - was.until) < TICK
            ? was
            : { graph: graph!, files, silent, until, ...(shut && { shut }) },
        );
      }
      timer = window.setTimeout(look, document.hidden ? HIDDEN : LOOK);
    }
    const back = () => void (document.hidden || look());
    document.addEventListener('visibilitychange', back);
    void look();
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', back);
    };
  }, [graph]);
  return { live: live && live.graph === graph ? live : null, last };
}
