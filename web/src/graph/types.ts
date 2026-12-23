import type { Access } from '../access/types.ts';
import type { Change, Changed, Turn } from '../changes/types.ts';
import type { Part, Takes } from '../columns/types.ts';
import type { Some, Touch } from '../trace/carried.ts';
import type { Gap, LateFile, OddRows, Problem, Warning } from '../trace/types.ts';
import type { Details } from './details.ts';
import { STAGES as NAMED_STAGES, STATUS_WORD, type Stage, type Status } from '../design/shapes';

export type { Stage, Status };

/** The parts of graph.json that the canvas reads. The full contract is collector/src/pipeops/graph.schema.json. */
export interface GraphFile {
  schema_version: '1';
  platform: string;
  /** Who may see this file: the strictest label they are cleared for. */
  audience?: string;
  generated_at: string;
  nodes: GraphNode[];
  edges: { from: string; to: string; restricted?: true }[];
}

export interface GraphNode {
  id: string;
  name: string;
  kind: string;
  stage: Stage;
  layer?: string;
  domain?: string;
  /** Nobody set the domain; it is the one most of its neighbours have. */
  domain_guessed?: true;
  owner?: string;
  /** What is not real about it, in one sentence. */
  stand_in?: string;
  description?: string;
  status: Status;
  status_reason?: string;
  /** How dbt keeps it: `table`, `view`, `incremental`. */
  materialized?: string;
  last_run_at?: string;
  rows?: number;
  history?: { at: string; state: string; duration_s?: number }[];
  tests_run?: number;
  tests_failed?: number;
  tests_warned?: number;
  sensitivity: string;
  sensitivity_inherited: string;
  restricted?: true;
  tags?: string[];
  /** The map stops here: nobody told what fills it, all or part of it, or what reads it. */
  source_unknown?: true;
  reader_unknown?: true;
  /** The task that probably fills it, when nothing says so. */
  loader?: Suggested;
  /** Queries on it by anyone but the pipelines, when there is a week or more of query log. */
  reads?: number;
  /** Nobody read it or anything made from it since then, which is when the query log starts. */
  unused_since?: string;
  /** What dbt spent on building and testing it, and people on queries that read it. */
  built?: Spent;
  asked?: Spent;
  /** The pages or charts of a dashboard, or the tables of a source system. */
  parts?: Inside[];
  /** What a listing of the bucket shows, whatever the run reported. */
  files?: { count: number; last_at?: string; last_bytes?: number };
  /** Columns that show values of a table with a stricter label. */
  carries?: { table: string; column: string; from: [table: string, column: string]; level: string }[];
  columns?: Column[];
  /** What dbt tests say about more than one column. */
  tests?: Promised[];
  /** The tables it joins, the most used first. */
  joins?: Joined[];
  /** Its SQL on GitHub, as dbt read it. */
  sql?: string;
  /** Nobody could tell what its columns are made of. */
  columns_unknown?: true;
}

export interface Suggested {
  task: string;
  why: 'time' | 'name' | 'order';
}

export interface Spent {
  runs: number;
  seconds: number;
  /** Billed by BigQuery. */
  bytes?: number;
}

export interface Inside {
  name: string;
  /** The tables it reads, or for a source system the ones it fills. */
  tables?: string[];
  source_unknown?: true;
  /** What dbt calls it, when it is one of dbt's metrics. */
  metric?: string;
  description?: string;
  formula?: string;
}

export interface Column {
  name: string;
  type?: string;
  description?: string;
  /** What its table does to fill it, as SQL. */
  formula?: string;
  /** Its values could stop coming, and a dashboard or file be wrong, without a test that notices. */
  unwatched?: true;
  /** Marked as personal data, in whatever words its owner uses. */
  pii?: unknown;
  tests?: Promised[];
}

export interface Joined {
  /** The other table, or itself. */
  to: string;
  /** Its column, and the one of the other table. */
  on: [mine: string, theirs: string][];
  declared?: true;
  /** How many tables join them so in their SQL. */
  used?: number;
  /** The condition says more than that. */
  more?: true;
}

/** What a dbt test says is always so. */
export interface Promised {
  is: string;
  /** How it went last. Missing when it never ran. */
  state?: 'pass' | 'warn' | 'fail';
  /** The first that are accepted. */
  values?: string[];
  /** The table that has every value too. */
  to?: string;
  columns?: string[];
  /** Its name in dbt, when it did not hold and the rows it refuses can be asked for. */
  test?: string;
}

export const STAGES = NAMED_STAGES.map(([stage]) => stage);
export const STAGE_LABEL = Object.fromEntries(NAMED_STAGES) as Record<Stage, string>;

/** Worst first. */
export const STATUSES: Status[] = ['failed', 'blocked', 'stale', 'ok', 'unknown'];
export const STATUS_LABEL = Object.fromEntries(
  STATUSES.map((s) => [s, STATUS_WORD[s][0].toUpperCase() + STATUS_WORD[s].slice(1)]),
) as Record<Status, string>;

export interface Run {
  at: string;
  /** Seconds. */
  size: number;
  state: 'ok' | 'failed' | 'skipped';
}

/** One thing on the canvas: a table, or the "+23" that stands for the tables of its cell that are not shown. */
export interface Tile {
  index: number;
  /** Stays the same between views, so a table can be followed from one picture to the next. */
  key: string;
  name: string;
  /** The name without what its place on the map already says, such as `stg_sales__`. */
  label: string;
  /** What most labels of its layer start with. All of them go without it where one has too little room. */
  shared?: string;
  kind: string;
  stage: Stage;
  domain: string;
  /** Its domain, where its lane stands for something else. */
  home?: string;
  status: Status;
  /** Confidential or secret by its label, or without one, by what it is built from. */
  guarded: boolean;
  /** Its lock is on the map: it is closed to who looks, or they look for labels. Else its hover and card say it. */
  locked?: boolean;
  tests: number;
  failedTests: number;
  /** They found bad rows and let them through. */
  warnedTests?: number;
  runs: Run[];
  /** Nobody checks this source, but something loaded from it successfully. */
  seen: boolean;
  /** Is not what someone asked for, and is shown, paler, because it feeds that. */
  guest: boolean;
  /** How many tables it reads from and how many read from it, shown or not. */
  fed: number;
  feeds: number;
  /** Tables in the same cell stay together, and all cells of a column share a place along the flow. */
  cell: string;
  column: number;
  in: number[];
  out: number[];
  node?: GraphNode;
  /** Only there for those who may see everything. */
  access?: Access;
  /** What its place in its group goes by, in a few letters. */
  say?: string;
  /** In which steps it is written again, as `1 3`. */
  nth?: string;
  /** A run is working on it. */
  busy?: boolean;
  /** It will probably come later than usual. */
  late?: LateFile;
  /** Why it failed or keeps old data. */
  problem?: Problem;
  /** On the first table of each problem: the reason in a few words, and how many tables wait for it. */
  why?: {
    text: string;
    /** How many tables wait for it, this one too when it waits itself. */
    waits: number;
  };
  /** What the map says about it. Without this it says everything. */
  details?: Details;
  /** Days or other periods that nothing was written to it for. */
  gap?: Gap;
  /** Its last write left fewer or more rows than usual, or none. */
  odd?: OddRows;
  /** What its tests found and let through. */
  warnings?: Warning[];
  /** The tables further up that something is wrong with, and where that ends up in this one. */
  touched?: Touch[];
  /** What of it waits for a failure or is late, if not all of it. */
  waits?: Some;
  /** The dashboards and files that hold what is wrong here. */
  spoils?: Tile[];
  /** What changed its code or its data, newest first. */
  changes?: Changed[];
  /** Its columns that are about to come, go or get another name. */
  turning?: { change: Change; turn: Turn }[];
  /** What the change that is on show does to it. */
  turned?: Changed;
  more?: More;
  /** It stands for one column of its table. */
  part?: Part;
  /** It uses the column that is followed, or may use it. */
  takes?: Takes;
}

interface More {
  /** Its layer is folded away, so it stands for the whole group. */
  all?: boolean;
  /** Tables it stands for. Once everything is shown there are none left, and it folds the cell again. */
  keys: string[];
  statuses: Map<Status, number>;
  /** What they do here, in place of "more". */
  word?: string;
}

export interface Link {
  index: number;
  from: number;
  to: number;
  /** Ribbon width on the canvas before it is squeezed onto a tile's edge. */
  width: number;
  /** Links between tables that it stands for. */
  count: number;
  /** Part of them that still carries fresh data, 0 to 1. */
  share: number;
  /** Both ends have the same problem. */
  held?: boolean;
  /** The path runs through something this audience may not know about. */
  restricted: boolean;
  /** The path runs through tables that a filter leaves out. */
  through?: true;
}

export interface View {
  /**
   * Every domain in its own lane, one set of tables by stage, the steps around one table, one run along time, or the
   * way of one column.
   */
  kind: 'lanes' | 'tables' | 'follow' | 'time' | 'path';
  tiles: Tile[];
  links: Link[];
  byKey: Map<string, number>;
  /** The table that is followed. */
  centre?: number;
  /** The other end, when only the way between two is on show. */
  other?: number;
  /** Room a plate needs for what is on it, when that is not the usual. */
  high?: number;
  least?: number;
  /** The lanes from first to last, when they have an order of their own. */
  lanes?: string[];
  /** Tables stay in the order that someone asked for. */
  sorted?: boolean;
  /** All tables of every cell in their order, folded away or not, for a later picture to keep. */
  order?: ReadonlyMap<string, readonly string[]>;
  /** Its columns hold tables of several stages, so they get no bands. */
  mixed?: boolean;
}
