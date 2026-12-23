import type { Plan } from '../again/types.ts';

export type State = 'ok' | 'failed' | 'blocked' | 'skipped' | 'queued' | 'running' | 'unknown';

/** What the canvas reads of traces.json and traces/<id>.json, as they arrive. */
export interface SummaryFile {
  id: string;
  name: string;
  /** What Airflow calls it. */
  run_id?: string;
  status: State;
  status_reason?: string;
  queued_at?: string;
  start?: string;
  end?: string;
  /** For how many of its seconds nothing of it worked. */
  waited_s?: number;
  trigger?: { kind: string; trace?: string };
  /** Start of the period whose data it handled. */
  data_from?: string;
  cause?: Pick<Cause, 'text' | 'sure' | 'problem' | 'by_hand'>;
  spans: number;
  failed: number;
  steps?: { name: string; kind: string; status: State; start?: string; end?: string }[];
  tables: { node: string; span: string; status: State; start?: string; end?: string; rows?: number }[];
}
export interface ListFile {
  generated_at: string;
  traces: SummaryFile[];
  problems?: Problem[];
  late?: LateFile[];
  gaps?: GapFile[];
  counts?: OddRows[];
  warnings?: Warning[];
  carried?: Carried[];
  again?: Plan[];
}
/** A table that its last write left with fewer or more rows than usual, or with none. */
export interface Rows {
  /** Only missing with `cut`. */
  rows?: number;
  /** dbt was told to leave out all rows, or all but the latest. */
  cut?: 'empty' | 'sample';
  /** Missing when it was never anything but empty. */
  usual?: number;
}
export interface OddRows extends Rows {
  node: string;
  trace: string;
  /** The table it is made of whose rows say what is usual, else its own past does. */
  follows?: string;
  since: string;
}
/** A test that found bad rows and lets them through. */
export interface Warning {
  node: string;
  test: string;
  /** 13 rows without campaign_id. */
  text: string;
  trace: string;
  since: string;
  /** What it found in its last runs, oldest first. */
  runs: { trace: string; rows: number }[];
}
/** It is built on a table that lacks something or holds bad rows, near or far. */
export interface Carried {
  node: string;
  from: string;
  /** The only columns it can touch. */
  columns?: string[];
  /** What a run brought further up when this was built, and what it has brought since. It is fine there now. */
  rows?: number;
  now?: number;
  /** How it was built further up when this was. It has all rows again by now. */
  cut?: Rows['cut'];
}
/** What a pipeline left out, though it handles one period after the other. */
export interface GapFile {
  pipeline: string;
  every: 'month' | 'day' | 'hour';
  none: string[];
  tables: { node: string; lacks: string[] }[];
}
/** Periods without a run of a pipeline, or without data in a table. Times are milliseconds. */
export interface Gap {
  pipeline: string;
  every: GapFile['every'];
  /** Every period it should have, oldest first. */
  due: number[];
  lacks: ReadonlySet<number>;
}
export interface Gaps {
  pipelines: Map<string, Gap>;
  tables: Map<string, Gap>;
}
/** What failed for one reason, over all runs. All but `times` is about the last time it happened. */
export interface Problem {
  /** Stays the same, also when it comes back. */
  id: string;
  sure: Cause['sure'];
  text: string;
  /** The last run it happened in, and the span whose message explains it. */
  trace: string;
  span: string;
  /** Tables where it began, often further upstream than what failed. */
  began: string[];
  failed: string[];
  held_up: string[];
  changes?: string[];
  /** The latest is in front. `over` is missing while it still goes on. */
  times: { since: string; last: string; over?: string; runs: string[] }[];
}
/** Something that will probably not be there at its usual time. */
export interface LateFile {
  node: string;
  usual: string;
  /** Missing when it will not come until someone does something. */
  expected?: string;
  earliest?: string;
  latest?: string;
  /** Not due yet, so the table is still as new as it should be. */
  ahead?: true;
  /** The run that never started. */
  missing?: { pipeline: string; due: string; since: string };
  /** The run and the step that hold it up, if that run started. */
  trace?: string;
  span?: string;
  sure: Cause['sure'];
  text: string;
}
export interface LinkFile {
  trace?: string;
  span?: string;
  why: 'data' | 'order' | 'trigger' | 'retry';
  node?: string;
}
export interface SpanFile {
  id: string;
  parent?: string;
  name: string;
  kind: string;
  status: State;
  status_reason?: string;
  queued_at?: string;
  start?: string;
  end?: string;
  writes?: string[];
  checks?: string[];
  rows?: number;
  after?: LinkFile[];
  log?: { url?: string; tail?: string[]; of?: number };
}
/** Why a run failed, or what a run that is going waits for: the span that did, and the table where it began, often further upstream. */
export interface Cause {
  span: string;
  trace?: string;
  node?: string;
  kind: string;
  sure: 'known' | 'likely' | 'guess';
  text: string;
  quote?: string;
  /** The id of the problem it is part of. */
  problem?: string;
  /** Someone stopped it after that. */
  by_hand?: true;
  /** Changes to the code that may have caused it, the nearest first. */
  changes?: string[];
}
/** Something that was not as usual. Seconds, a count for `rows` and `retry`, a factor for `everything`. */
export interface Change {
  span: string;
  what: 'slower' | 'growing' | 'queue' | 'event' | 'everything' | 'retry' | 'rows' | 'code';
  usual?: number;
  now?: number;
  /** The table whose rows say what is usual. */
  follows?: string;
  /** For retries: why the first tries failed. */
  text?: string;
  sure?: Cause['sure'];
}
/** What a run stands still for. */
type Wait = 'schedule' | 'queue' | 'event' | 'again';
/** What the time of a run went to. All parts together are its length. */
export interface Spent {
  what: 'build' | 'test' | 'load' | 'other' | 'start' | 'stop' | 'beside' | 'retry' | Wait;
  seconds: number;
}
export interface TraceFile {
  generated_at: string;
  summary: SummaryFile;
  spans: SpanFile[];
  /** Worked out by the collector. */
  analysis?: {
    usual_s?: number;
    causes?: Cause[];
    held_up?: string[];
    spent?: Spent[];
    slow_path?: { span: string; trace?: string }[];
    changes?: (Change & { trace?: string })[];
  };
}

/** Times are milliseconds. Something still running ends when the file was made. */
export interface Period {
  /** Missing when it never started. */
  start?: number;
  end?: number;
}
/** What one run did to one table. */
export interface Visit extends Period {
  node: string;
  span: string;
  status: State;
  rows?: number;
}
/** One task of a run, or something the run waited for. */
export interface Step extends Period {
  name: string;
  waits: boolean;
  status: State;
}
/** What is known about the data in a table. */
export interface Past {
  node: string;
  /** Everything loaded before this moment is in it. Of its sources, the one read longest ago decides. */
  asOf: number;
  /** How many runs it came through. */
  runs: number;
  /** The first table on the way that has not read the newest data yet, and which table that is in. */
  behind?: { node: string; name: string; by: string; newer: string; at: number };
}
/** One run of a pipeline, or all runs that led to what is in one table. */
export interface Run {
  id: string;
  name: string;
  /** What Airflow calls it. */
  runId?: string;
  status: State;
  reason?: string;
  trigger?: string;
  /** Why it failed, in one sentence. */
  cause?: SummaryFile['cause'];
  /** The day whose data it handled, when that is another day than the one it ran on. */
  dataOf?: number;
  /** Start of the period it handled, also when that is the day it ran on. */
  period?: number;
  /** Only there when this is not one run. */
  past?: Past;
  start: number;
  end: number;
  /** Milliseconds in which nothing of it worked. */
  waited: number;
  spans: number;
  steps: Step[];
  visits: Map<string, Visit>;
}
/** One piece of work in a run. */
export interface Span extends Period {
  id: string;
  name: string;
  kind: string;
  status: State;
  reason?: string;
  /** It waited from here until it started. */
  queued?: number;
  parent?: Span;
  children: Span[];
  writes: string[];
  checks: string[];
  rows?: number;
  after: LinkFile[];
  log?: SpanFile['log'];
  /** It came after the open table had read, so nothing of it is in there. */
  later?: true;
}
export interface Trace {
  run: Run;
  root: Span;
  byId: Map<string, Span>;
  /** Tests by the table they check. */
  tests: Map<string, Span[]>;
  /** Spans that decided how long the run took: speed up any other and it ends at the same time. */
  slow: Set<string>;
  /** The first failure is in front. */
  causes: Cause[];
  /** Tables that keep old data because of it, also those outside this run. */
  held: Set<string>;
  /** Tables that have not read the newest data yet, with the table that has it. */
  behind: Map<string, string>;
  changes: Map<string, Change[]>;
  /** The longest part is in front. */
  spent: Spent[];
  /** How long this pipeline usually takes, in milliseconds. Missing while too few runs are known. */
  usual?: number;
}
