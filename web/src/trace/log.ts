import type { Span } from './types.ts';

export interface Log {
  lines: string[];
  /** How many there were, when that is known. */
  of?: number;
  /** The whole log, where this browser can open it. */
  url?: string;
  /** The step that wrote it. */
  step: string;
}

/** What is said about a step in a log: its own, that of its last try, or that of the task it was part of. */
export function logOf(span: Span): Log | null {
  const tries = span.children.filter((s) => s.kind === 'attempt').reverse();
  const spans = [span, ...tries];
  for (let up = span.parent; up; up = up.parent) spans.push(up);
  const found = spans.find((s) => s.log?.tail?.length) ?? spans.find((s) => s.log?.url);
  if (!found) return null;
  const { tail = [], of, url } = found.log!;
  const step = found.kind === 'attempt' ? (found.parent?.name ?? found.name) : found.name;
  return { lines: tail.map(withoutClock), of, url: opens(url) ? url : undefined, step };
}

/** The time is on the bars already. */
const withoutClock = (line: string) => line.replace(/^\[?(\d{4}-\d\d-\d\d[T ])?\d\d:\d\d:\d\d\S*\s*/, '');

const HERE = /^(localhost|127\.\d+\.\d+\.\d+|\[::1\])$/;
/** An address on someone's own computer leads nowhere, or somewhere else, for anybody else. */
export function opens(url: string | undefined, host = globalThis.location?.hostname ?? ''): boolean {
  if (!url || !URL.canParse(url)) return false;
  const { protocol, hostname } = new URL(url);
  return /^https?:$/.test(protocol) && (!HERE.test(hostname) || HERE.test(host));
}
