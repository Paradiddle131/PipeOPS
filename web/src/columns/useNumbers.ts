import { useEffect, useState } from 'react';
import type { Asked } from './types.ts';

/** A row and a column of it that fit what was typed. The number itself comes once the hit is asked for. */
export interface Hit {
  hit: string;
  table: string;
  column: string;
  row: Asked['row'];
}
interface Hits {
  hits: Hit[];
  more: boolean;
  /** Tables that gave no answer. */
  silent: number;
}
/** A row that a test refuses. */
export interface RefusedRow extends Hit {
  /** The values the test is about, or what else is in a row without a name. */
  beside: Asked['row'];
  times: number;
}
/** Where to look. Without it, in every table that dashboards and files are made from. */
export interface Within {
  table: string;
  column?: string;
}
export interface Ask {
  find: (text: string, within: Within | null, signal: AbortSignal) => Promise<Hits>;
  follow: (hit: string) => Promise<Asked>;
  /** Follows a number once more, next to that of the last day before it or of a week before. */
  compare: (id: string, week: boolean) => Promise<Asked>;
  /** The next few rows that a test refuses. After `most` nobody can see more. */
  refused: (
    table: string,
    test: string,
    skip: number,
  ) => Promise<{ rows: RefusedRow[]; all: number; most: number }>;
}

/** Questions to a running PipeOPS that can reach the warehouse. */
export function askAt(graph: string): Ask {
  async function post(question: object, signal?: AbortSignal) {
    const answer = await fetch(`./graphs/${encodeURIComponent(graph)}/ask`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(question),
      signal,
    }).catch((e) => {
      throw signal?.aborted ? e : new Error('PipeOPS does not answer');
    });
    const said = await answer.json().catch(() => ({}));
    if (!answer.ok) throw new Error(said.error ?? 'That did not work');
    return said;
  }
  return {
    find: (text, within, signal) => post({ text, in: within?.table, column: within?.column }, signal),
    follow: (hit) => post({ hit }),
    compare: (beside, week) => post({ beside, days: week ? 7 : null }),
    refused: (table, test, skip) => post({ in: table, refused: test, skip }),
  };
}

/** `10,599.03`, `€ 10.6k` or `12.5%`, and not the 7 in a name. */
export const isNumber = (text: string) =>
  /^[(\-−]?\s*[€$£]?\s*\d[\d.,\s]*(k|m|mln|b|bn)?\s*%?\)?$/i.test(text.trim()) &&
  (text.match(/\d/g)!.length > 2 || /[.,€$£%a-z]/i.test(text));

const PAUSE = 250;
interface Found extends Hits {
  for: string;
  error?: string;
}

/** The rows that fit, or null when what was typed is no question. The last ones stay until there are others. */
export function useNumbers(ask: Ask | null, text: string, within: Within | null) {
  const typed = text.trim();
  const wanted = !!ask && (within ? !!within.column || !!typed : isNumber(typed));
  const [found, setFound] = useState<Found | null>(null);
  useEffect(() => {
    if (!wanted) return setFound(null);
    const stop = new AbortController();
    const done = (now: Found) => stop.signal.aborted || setFound(now);
    const timer = window.setTimeout(
      () =>
        ask.find(typed, within, stop.signal).then(
          (hits) => done({ ...hits, for: typed }),
          (e: Error) => done({ hits: [], more: false, silent: 0, for: typed, error: e.message }),
        ),
      typed ? PAUSE : 0,
    );
    return () => {
      clearTimeout(timer);
      stop.abort();
    };
  }, [ask, wanted, typed, within]);
  return { wanted, found, looking: wanted && found?.for !== typed };
}
