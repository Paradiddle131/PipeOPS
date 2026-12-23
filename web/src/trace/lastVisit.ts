import { useEffect, useState } from 'react';

const HOUR = 3_600_000;

/**
 * How new the platform was the last time someone was here, so that what came since can say so. Looking again within
 * an hour is the same visit. Undefined on the first one, and where the browser keeps nothing.
 */
export function useLastVisit(graph: string | undefined, made: number): number | undefined {
  const [seen, setSeen] = useState<{ graph?: string; before?: number }>({});
  useEffect(() => {
    if (!graph || !made) return;
    const name = `visit of ${graph}`;
    try {
      const last = JSON.parse(localStorage.getItem(name) ?? '{}') as {
        at?: number;
        made?: number;
        before?: number;
      };
      const before = Date.now() - (last.at ?? 0) > HOUR ? last.made : last.before;
      localStorage.setItem(name, JSON.stringify({ at: Date.now(), made, before }));
      setSeen({ graph, before });
    } catch {
      // a private window
    }
  }, [graph, made]);
  return seen.graph === graph ? seen.before : undefined;
}
