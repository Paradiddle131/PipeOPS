import { readFileSync } from 'node:fs';
import { readGraph, type Said } from '../../src/graph/load.ts';
import type { GraphFile, GraphNode } from '../../src/graph/types.ts';
import type { Room } from '../../src/graph/views.ts';

export const room = (slots: number, more: Partial<Room> = {}): Room => ({
  slots,
  opened: new Map(),
  ...more,
});

export const example = (id: string) =>
  readGraph(JSON.parse(readFileSync(new URL(`../../public/graphs/${id}.json`, import.meta.url), 'utf8')));

/** A small graph from `stage:id` names and links between them. */
export function graph(
  nodes: (Partial<GraphNode> & { id: string; stage: GraphNode['stage'] })[],
  links: string[],
  said?: Said,
) {
  const file: GraphFile = {
    schema_version: '1',
    platform: 'test',
    generated_at: '2026-01-01T00:00:00Z',
    nodes: nodes.map((n) => ({
      name: n.id,
      kind: 'model',
      status: 'ok',
      sensitivity: 'internal',
      sensitivity_inherited: 'internal',
      ...n,
    })),
    edges: links.map((l) => ({ from: l.split('>')[0], to: l.split('>')[1] })),
  };
  return readGraph(file, said);
}
