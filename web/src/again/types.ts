import type { GapFile } from '../trace/types.ts';

/** Some runs of a pipeline that somebody has to start, or one that starts by itself after the steps before it. */
export interface Redo {
  pipeline: string;
  /** `fill`: periods that never ran. `send`: a file has to come first. `wait`: it goes on by itself. */
  how: 'again' | 'fill' | 'send' | 'wait';
  /** The tasks to begin with. All of them when missing. */
  from?: string[];
  every?: GapFile['every'];
  periods?: string[];
  runs?: string[];
  tables?: string[];
  /** Files that went out before and go out again. */
  sent?: string[];
  /** Tables that only take new rows, and may not see what came late. */
  incremental?: string[];
  commands?: string[];
}
/** What puts a problem or missing days right, step by step. */
export interface Plan {
  for: { problem?: string; gap?: string }[];
  /** What has to happen before any step can go well. */
  first?: 'fix' | 'answer';
  steps: Redo[];
}
