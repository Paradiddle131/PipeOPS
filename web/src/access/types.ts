/** access.json, which only those who may see everything get. The contract is collector/src/pipeops/access.schema.json. */
export interface AccessFile {
  since?: string;
  until?: string;
  /** What each narrower audience can't open, and which of those tables it doesn't know about. */
  closed: Record<string, { tables: string[]; hidden: string[] }>;
  /** Reports and files that can show personal data. */
  given: { node: string; personal: [table: string, column: string][]; to: string[] }[];
  reads: Read[];
  /** The heaviest first. */
  queries?: Query[];
}

/** The same question asked again counts as one, whatever values it asked for. */
export interface Query {
  sql: string;
  who: string[];
  tables: string[];
  times: number;
  seconds: number;
  bytes?: number;
  last: string;
}

/** What one account read from one table. */
export interface Read {
  who: string;
  table: string;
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
  queries: Query[];
  /** Personal columns that a report or file can show. */
  gives: [table: string, column: string][];
}
