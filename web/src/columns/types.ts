/** The parts of columns.json and of the values files that the canvas reads. The contracts are in collector/. */
export type How =
  | 'identity'
  | 'transformation'
  | 'aggregation'
  | 'conditional'
  | 'window'
  | 'filter'
  | 'join'
  | 'group_by'
  | 'sort';

export interface ColumnsFile {
  tables: Record<string, { from?: Record<string, [table: string, column: string, how: How][]> }>;
}

type Row = Record<string, string | null>;
interface Where {
  trace: string;
  span: string;
}
/** A number someone asked about. */
export interface Asked {
  id: string;
  /** When it was followed last. */
  at: string;
  table: string;
  column: string;
  row: Row;
  value?: string;
  /** The dashboard or file it was seen in. */
  through?: string;
}
export interface Cell {
  id: number;
  row: Row;
  value?: string | null;
  loaded?: Record<string, string>;
  run?: Where;
  /** It was loaded after the number was built, so it is not in there, or maybe not. */
  late?: true | 'maybe';
  /** It was loaded again after the number was built, which had it already. */
  again?: true;
  check?: 'same' | 'different' | 'gone';
  now?: string | null;
  from?: { cell: number; part?: string; times?: number }[];
  more?: { cells: number; part?: string };
  too_many?: true;
}
export interface Step {
  table: string;
  column: string;
  run?: Where;
  code?: { file: string; commit: string; at?: string; subject?: string; url?: string; newer?: number };
  personal?: true;
  restricted?: true;
  ends?: 'source' | 'no_sql' | 'unreadable' | 'failed';
  cells: Cell[];
}
export interface ValueFile {
  id: string;
  asked: Omit<Asked, 'id' | 'at'>;
  steps: Step[];
}

/** One column on the way of a value. It stands on the map in place of its table. */
export interface Part {
  table: string;
  /** `*` stands for the rows themselves. */
  column: string;
  /** What was done to make it, or null where it comes in. */
  how: How | null;
  /** It only decides which rows count. */
  steers: boolean;
  /** Its table reads the one before it, and nobody could tell which columns. */
  unknown?: true;
  /** With a number: what is in it here, and how much of the number each row gives, the largest first. */
  step?: Step;
  shares?: { size: number; late: boolean }[];
  /** All of it came after the number was built. */
  late?: boolean;
}
