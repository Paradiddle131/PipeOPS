import { useEffect, useMemo, useRef, useState } from 'react';
import type { Plan } from '../again/types.ts';
import { load, type Live } from '../live/useLive.ts';
import {
  readCarried,
  readGaps,
  readLate,
  readOdd,
  readProblems,
  readRuns,
  readTrace,
  readWarnings,
} from './load.ts';
import type { Carried, LateFile, ListFile, OddRows, Problem, Run, TraceFile, Warning } from './types.ts';

const NO_RUNS: Run[] = [];
const NO_PROBLEMS = new Map<string, Problem>();
const NOTHING_LATE = new Map<string, LateFile>();
const NOTHING_ODD = new Map<string, OddRows>();
const NO_WARNINGS = new Map<string, Warning[]>();
const NONE_CARRIED = new Map<string, Carried[]>();
const NO_PLANS: Plan[] = [];
const NO_GAPS = readGaps({ generated_at: '', traces: [] });

/**
 * The runs of a platform, and every span of the open one. `graph` is empty for a platform without traces. In a live
 * one, a run that ended stays the same object, so that nothing on screen is drawn again for it.
 */
export function useRuns(graph: string | undefined, open: string | null, live: Live | null) {
  const [list, setList] = useState<{ graph: string; file: ListFile | null } | null>(null);
  const [trace, setTrace] = useState<TraceFile | null>(null);
  const known = useRef(new Map()).current;
  const folder = graph && `./graphs/${encodeURIComponent(graph)}`;
  const version = live?.files.traces;
  useEffect(() => {
    if (graph) return load<ListFile>(`${folder}/traces.json`, version, (file) => setList({ graph, file }));
  }, [graph, version]);
  const file = list && list.graph === graph ? list.file : null;
  const going = file?.traces.some((t) => !t.end);
  /** Until when a run that is going is known to go on. */
  const until = going ? live?.until : undefined;
  const runs = useMemo(() => (file ? readRuns(file, until, known) : NO_RUNS), [file, until]);
  const problems = useMemo(() => (file ? readProblems(file) : NO_PROBLEMS), [file]);
  const late = useMemo(() => (file ? readLate(file) : NOTHING_LATE), [file]);
  const gaps = useMemo(() => (file ? readGaps(file) : NO_GAPS), [file]);
  const odd = useMemo(() => (file ? readOdd(file) : NOTHING_ODD), [file]);
  const warnings = useMemo(() => (file ? readWarnings(file) : NO_WARNINGS), [file]);
  const carried = useMemo(() => (file ? readCarried(file) : NONE_CARRIED), [file]);
  const run = runs.find((r) => r.id === open) ?? null;
  const said = useMemo(() => JSON.stringify(file?.traces.find((t) => t.id === open)), [file, open]);
  useEffect(() => {
    if (run)
      return load<TraceFile>(`${folder}/traces/${run.id}.json`, live ? hash(said) : undefined, setTrace);
  }, [graph, run?.id, said]);
  const goes = trace && !trace.summary.end;
  const read = useMemo(
    () => trace && readTrace(trace, (goes && live?.until) || undefined),
    [trace, goes && live?.until],
  );
  return {
    made: file ? Date.parse(file.generated_at) : 0,
    runs,
    problems,
    late,
    gaps,
    odd,
    warnings,
    carried,
    plans: file?.again ?? NO_PLANS,
    ready: !graph || list?.graph === graph,
    run,
    trace: run && read?.run.id === run.id ? read : null,
  };
}

/** Short and different for different texts, which is all that a server has to see. */
function hash(text: string) {
  let sum = 0;
  for (let i = 0; i < text.length; i++) sum = (Math.imul(sum, 31) + text.charCodeAt(i)) | 0;
  return (sum >>> 0).toString(36);
}
