import { useLayoutEffect, useRef, useState } from 'react';
import type { Stage } from '../graph/types.ts';
import type { Run } from './types.ts';
import { lineOf } from './timeline.ts';
import { paintWall } from './wall.ts';

interface Props {
  run: Run;
  stageOf: (node: string) => Stage | undefined;
  head?: number | null;
  /** Milliseconds from side to side, when runs next to each other share a scale. */
  span?: number;
  /** The least of that for a long wait, so that its length can be written there. */
  room?: number;
}

/** The picture of a run as an element. */
export function Wall({ run, stageOf, head = null, span, room }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useLayoutEffect(() => {
    const watch = new ResizeObserver(([e]) => setSize(e.contentRect));
    watch.observe(canvas.current!);
    return () => watch.disconnect();
  }, []);
  useLayoutEffect(() => {
    const { width, height } = size;
    if (!width || !height) return;
    const density = Math.min(2, devicePixelRatio || 1);
    Object.assign(canvas.current!, { width: width * density, height: height * density });
    const pen = canvas.current!.getContext('2d')!;
    pen.scale(density, density);
    const line = lineOf(run, room);
    const visits = [...run.visits.values()];
    paintWall(pen, visits, line, span ?? line.length, width, height, stageOf, head, run.steps);
  }, [size, run, head, span, room, stageOf]);
  return <canvas ref={canvas} aria-hidden="true" />;
}
