import { useId } from 'react'
import type { Stage } from './shapes'

export interface Line {
  /** Where the ribbon leaves and arrives, in canvas units. */
  from: { x: number; y: number }
  to: { x: number; y: number }
  /** The flow runs top to bottom instead of left to right. */
  down?: boolean
}

/** The curve of a ribbon. */
export function curve({ from, to, down = false }: Line) {
  const point = (x: number, y: number) => `${x},${y}`
  if (down) {
    const bend = (to.y - from.y) / 2
    return `M${point(from.x, from.y)} C${point(from.x, from.y + bend)} ${point(to.x, to.y - bend)} ${point(to.x, to.y)}`
  }
  const bend = (to.x - from.x) / 2
  return `M${point(from.x, from.y)} C${point(from.x + bend, from.y)} ${point(to.x - bend, to.y)} ${point(to.x, to.y)}`
}

interface Props {
  line: Line
  width: number
  fromStage: Stage
  toStage: Stage
  /** The table it arrives at failed. */
  toFailed?: boolean
  /** Share that still carries fresh data: 1 is full, 0 is a hollow bed, in between is a thinner stream in a hollow bed. */
  fresh?: number
  /** Marks where the flow stopped. Set it on one ribbon per failed table. */
  broken?: boolean
}

/** The link between two tiles. It never moves. An SVG group, so draw it inside the canvas's own <svg>. */
export function Ribbon({ line, width, fromStage, toStage, toFailed = false, fresh = 1, broken = false }: Props) {
  const gradient = useId()
  const path = curve(line)
  const wet = width * fresh
  const stop = line.down
    ? { x: line.from.x + (line.to.x - line.from.x) * 0.12, y: line.from.y + 62 }
    : { x: line.from.x + 26, y: line.from.y }
  return (
    <g className="ribbon">
      {fresh < 1 && (
        <>
          <path className="bed" d={path} strokeWidth={width} />
          <path className="bed-floor" d={path} strokeWidth={Math.max(0.5, width - 3)} />
        </>
      )}
      {fresh > 0 && (
        <>
          <linearGradient id={gradient} gradientUnits="userSpaceOnUse" x1={line.from.x} y1={line.from.y} x2={line.down ? line.from.x : line.to.x} y2={line.down ? line.to.y : line.from.y}>
            <stop offset=".1" stopColor={`var(--${fromStage})`} />
            <stop offset=".9" stopColor={`var(--${toFailed ? 'failed' : toStage})`} />
          </linearGradient>
          <path className="water" d={path} stroke={`url(#${gradient})`} strokeWidth={wet} />
        </>
      )}
      {broken && <path className="break" d="M-7-7 7 7M7-7-7 7" transform={`translate(${stop.x} ${stop.y})`} />}
    </g>
  )
}

/** Ribbon width for a table's row count: ten times the rows adds one unit. Unknown counts get a thin ribbon. */
export const ribbonWidth = (rows?: number) => (rows ? Math.max(2, Math.min(8, Math.log10(Math.max(rows, 10)))) : 2)
