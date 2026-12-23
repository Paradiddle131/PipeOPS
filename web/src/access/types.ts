/** access.json, which only those who may see everything get. The contract is collector/src/pipeops/access.schema.json. */
export interface AccessFile {
  since?: string;
  until?: string;
  /** What each narrower audience can't open, and which of those tables it doesn't know about. */
  closed: Record<string, { tables: string[]; hidden: string[] }>;
  /** Reports and files that can show personal data. */
  given: { node: string; personal: [table: string, column: string][]; to: string[] }[];
  reads: Read[];
  answered?: ({ node: string } & Answered)[];
  /** The personal columns of each table that has some. */
  personal: Record<string, string[]>;
  rights?: Rights;
}

/** What an agent answered with dbt's metrics, and with which figures that were wrong right then. */
export interface Answered {
  given: number;
  wrong: number;
  /** Of the wrong ones the newest, newest first. `from` are the tables where it began. */
  last: { at: string; metrics: string[]; from: string[]; who?: string }[];
}

/** Who may read what, by the warehouse's own rights. */
export interface Rights {
  asked_at: string;
  /** What could not be asked. More people may read then. */
  lacks?: string[];
  everything: string[];
  groups: string[];
  given: (Right & { who: string; tables: string[] })[];
  /** Tables with a stricter label than these are cleared for. */
  above: [table: string, who: string][];
}
export interface Right {
  /** Only these. */
  columns?: string[];
  /** They can be closed to them all the same. */
  unsure?: string[];
  /** The roles that have it. */
  by?: string[];
  some_rows?: true;
}
/** Someone who may read a table. */
export interface May extends Right {
  who: string;
  /** Whatever it is. */
  everything?: true;
  group?: true;
  above?: true;
}

/** What one account read from one table. */
export interface Read {
  who: string;
  table: string;
  /** Who that is on the map. */
  node?: string;
  /** Those whose values came out. */
  columns: string[];
  personal?: string[];
  days: Record<string, number>;
  first: string;
  last: string;
  through?: string[];
  copied_to?: string[];
  exported?: number;
  refused?: number;
}

/** What is known about access to one table. */
export interface Access {
  /** Audiences that can't open it, and whether they know that it exists. */
  closed: { to: string; hidden: boolean }[];
  /** The last one to read it comes first. */
  reads: Read[];
  /** Personal columns that a report or file can show. */
  gives: [table: string, column: string][];
  answered?: Answered;
  personal: string[];
  /** Missing when nobody asked the warehouse. */
  may?: May[];
  /** When the log of queries starts, if there is one. */
  since?: string;
  /** What this reader read. */
  did: Read[];
}
