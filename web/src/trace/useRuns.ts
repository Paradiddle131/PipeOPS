import { useEffect, useState } from 'react';
import { readGaps, readLate, readRuns, readTrace } from './load.ts';
import type { LateFile, Run, Trace } from './types.ts';

const NONE = {
  runs: [] as Run[],
  late: new Map<string, LateFile>(),
  gaps: readGaps({ generated_at: '', traces: [] }),
};

export async function read(path: string) {
  const answer = await fetch(path);
  if (!answer.ok) throw new Error(`${path} could not be read.`);
  return answer.json();
}

/** The runs of a platform, and every span of the open one. `graph` is empty for a platform without traces. */
export function useRuns(graph: string | undefined, open: string | null) {
  const [list, setList] = useState({ graph: '', ...NONE });
  const [trace, setTrace] = useState<Trace | null>(null);
  useEffect(() => {
    if (!graph) return;
    let current = true;
    read(`./graphs/${encodeURIComponent(graph)}/traces.json`).then(
      (file) =>
        current && setList({ graph, runs: readRuns(file), late: readLate(file), gaps: readGaps(file) }),
      () => current && setList({ graph, ...NONE }),
    );
    return () => void (current = false);
  }, [graph]);
  const { runs, late, gaps } = list.graph === graph ? list : NONE;
  const run = runs.find((r) => r.id === open) ?? null;
  useEffect(() => {
    if (!run) return;
    let current = true;
    read(`./graphs/${encodeURIComponent(graph!)}/traces/${run.id}.json`).then(
      (file) => current && setTrace(readTrace(file)),
      () => current && setTrace(null),
    );
    return () => void (current = false);
  }, [graph, run]);
  return {
    runs,
    late,
    gaps,
    ready: !graph || list.graph === graph,
    run,
    trace: run && trace?.run.id === run.id ? trace : null,
  };
}
