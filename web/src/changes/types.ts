import type { Stage } from '../graph/types.ts';

/** changes.json: what changed the tables. The contract is collector/src/pipeops/changes.schema.json. */
export interface ChangesFile {
  changes: Change[];
}

/** Something that landed on the main branch, or a pull request that is still open. */
export interface Change {
  id: string;
  state: 'merged' | 'open';
  draft?: true;
  title?: string;
  /** Of the pull request. */
  number?: number;
  url?: string;
  commit?: string;
  at: string;
  checks?: { state: 'ok' | 'failed' | 'running'; ran: number; failed: string[]; url?: string };
  touches?: Touch[];
  /** Pipelines whose own code it changes. */
  runs?: string[];
  /** Tables that are not there yet. `after` names other new ones that it reads. */
  adds?: { name: string; stage: Stage; domain?: string; reads: string[]; after?: string[] }[];
  /** Columns that come, go or get another name. Missing when nobody compared the queries. */
  columns?: Turn[];
  /** `node` still reads a column that is gone from the other table. */
  breaks?: { node: string; from: string; column: string }[];
  /** What comes after it and gets other data. */
  reaches?: string[];
  /** The first run with it. */
  first_run?: { trace: string; at: string; sure: 'known' | 'likely' };
  /** It landed, but no run used it yet. */
  not_yet?: true;
  /** It also changes something this audience may not see. */
  restricted?: true;
}

/** One column that a change takes away, brings or gives another name. */
export interface Turn {
  node: string;
  column: string;
  is: 'gone' | 'new' | 'renamed';
  to?: string;
  /** What read it before the change, and what reads the table while nobody knows which columns. */
  readers?: string[];
  unsure?: string[];
  /** The metrics it is part of, by name. */
  metrics?: string[];
  /** A run adds to this table: without a full refresh it fails, or the column stays out, or stays in. */
  grows?: 'fails' | 'missing' | 'stays';
  /** A run used the change, and the table still is as before. */
  not_yet?: true;
}

export interface Touch {
  node: string;
  how: 'query' | 'macro' | 'setting' | 'seed' | 'load' | 'project' | 'config' | 'new' | 'removed' | 'metric';
  sure: 'known' | 'likely' | 'guess';
  via?: string;
  /** `*` stands for the rows. */
  columns?: string[];
}

/** One change to one table. Without a touch only its data changes, or the pipeline that writes it. */
export interface Changed {
  change: Change;
  touch?: Touch;
  /** It reads a column that the change takes away. */
  breaks?: string;
  /** Only a new table reads it. */
  read?: true;
  /** It is a new table itself. */
  added?: true;
}
