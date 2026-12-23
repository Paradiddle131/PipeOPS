import { useEffect, useState } from 'react';
import type { Tile, View } from '../graph/types.ts';
import { load, type Live } from '../live/useLive.ts';
import type { Run } from '../trace/types.ts';
import type { Change, Changed, ChangesFile } from './types.ts';

const NONE: Change[] = [];

/** What changed the code, newest first. `ready` once it is there, or is known not to be. */
export function useChanges(
  graph: string | undefined,
  live: Live | null,
): { changes: Change[]; ready: boolean } {
  const version = live?.files.changes;
  const [found, setFound] = useState({ graph: '', changes: NONE });
  useEffect(() => {
    if (!graph) return;
    const path = `./graphs/${encodeURIComponent(graph)}/changes.json`;
    return load<ChangesFile>(path, version, (file) => setFound({ graph, changes: file?.changes ?? NONE }));
  }, [graph, version]);
  const ready = !graph || found.graph === graph;
  return { changes: graph && ready ? found.changes : NONE, ready };
}

/** Puts every change on the tables it touches, on those that get other data, and on what a changed pipeline writes. */
export function withChanges(all: View, changes: Change[], runs: Run[]): View {
  if (!changes.length) return all;
  const lists = new Map<string, Changed[]>();
  const add = (key: string, changed: Changed) => {
    const list = lists.get(key) ?? [];
    if (list.at(-1)?.change !== changed.change) lists.set(key, [...list, changed]);
  };
  const turning = new Map<string, NonNullable<Tile['turning']>>();
  const written = new Map<string, Set<string>>();
  for (const { name, visits } of runs)
    for (const key of visits.keys()) written.set(name, (written.get(name) ?? new Set()).add(key));
  for (const change of changes) {
    for (const turn of change.columns ?? [])
      if (change.state === 'open' || change.not_yet || turn.not_yet)
        turning.set(turn.node, [...(turning.get(turn.node) ?? []), { change, turn }]);
    const broken = new Map(change.breaks?.map((b) => [b.node, b.column]));
    for (const touch of change.touches ?? [])
      add(touch.node, { change, touch, breaks: broken.get(touch.node) });
    for (const [key, breaks] of broken) add(key, { change, breaks });
    for (const key of change.reaches ?? []) add(key, { change });
    for (const key of change.adds?.flatMap((a) => a.reads) ?? [])
      if (lists.get(key)?.at(-1)?.change !== change) add(key, { change, read: true });
    for (const name of change.runs ?? []) for (const key of written.get(name) ?? []) add(key, { change });
  }
  return {
    ...all,
    tiles: all.tiles.map((t) => ({ ...t, changes: lists.get(t.key), turning: turning.get(t.key) })),
  };
}
