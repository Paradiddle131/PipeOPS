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
  tables: Record<
    string,
    {
      from?: Record<string, [table: string, column: string, how: How][]>;
      /** What it may use too, `*` for any column, because nobody could tell. */
      unsure?: [table: string, column: string][];
    }
  >;
}

type Row = Record<string, string | null>;
interface Where {
  trace: string;
  span: string;
}
/** The rows a total adds up: all, or those of some days. */
export interface Over {
  rows?: number;
  column?: string;
  from?: string;
  to?: string;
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
  /** It is the sum of all rows like `row`. */
  over?: Over;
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
  /** More rows are in the number than are listed. */
  partly?: true;
  cells: Cell[];
}
export interface ValueFile {
  id: string;
  asked: Omit<Asked, 'id' | 'at'>;
  steps: Step[];
  /** The same number of another day, once someone put the two side by side. */
  against?: Against;
}

/** Of every pair, the open number comes first. */
type Pair<T> = [now: T, then: T];
export interface Against {
  id: string;
  row: Row;
  value?: string;
  steps: {
    table: string;
    column: string;
    rows: Pair<number>;
    totals?: Pair<string>;
    into: [table: string, column: string][];
  }[];
  parted: Parting[];
  /** Between these nobody can tell whether rows were lost. */
  not_known: { table: string; from: string }[];
}
/** A place where the two can part. */
export interface Parting {
  how: 'came_in' | 'lost' | 'left_out' | 'repeated' | 'not_built';
  table: string;
  from?: string;
  rows?: Pair<number>;
  adds?: Pair<string>;
  holds?: Pair<string>;
  /** Only the day of these rows is known, not whether they belong to this number. */
  wider?: true;
  cells?: Pick<Cell, 'row' | 'value'>[];
}
/** Both numbers in one column: what is in them, and what was there and got no further. */
export interface Beside {
  day: string;
  rows?: Pair<number>;
  totals?: Pair<string | undefined>;
  stayed: Parting[];
}

/** What a dashboard, a file or a person does with the column that is followed. */
export interface Takes {
  /** What it goes by there. Empty when it only chooses rows. */
  names: string[];
  /** It reads the table, and nobody could tell which columns. */
  unsure?: true;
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
  beside?: Beside;
}
