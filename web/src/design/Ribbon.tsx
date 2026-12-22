import { useId } from 'react'
import type { Stage } from './shapes'

export interface Line {
  /** Where the ribbon leaves and arrives, in canvas units. */
  from: { x: number; y: number }
  to: { x: number; y: number }
  /** The flow runs top to bottom instead of left to right. */
  down?: boolean
}

/** The curve of a ribbon, moved sideways by `shift` units. */
export function curve({ from, to, down = false }: Line, shift = 0) {
  const point = (x: number, y: number) => `${x},${y}`
  if (down) {
    const bend = (to.y - from.y) / 2
    return `M${point(from.x + shift, from.y)} C${point(from.x + shift, from.y + bend)} ${point(to.x + shift, to.y - bend)} ${point(to.x + shift, to.y)}`
  }
  const bend = (to.x - from.x) / 2
  return `M${point(from.x, from.y + shift)} C${point(from.x + bend, from.y + shift)} ${point(to.x - bend, to.y + shift)} ${point(to.x, to.y + shift)}`
}

interface Props {
  line: Line
  width: number
  fromStage: Stage
  toStage: Stage
  /** The table it arrives at failed. */
  toFailed?: boolean
  /** Share that still carries fresh data: 1 flows, 0 is a dry bed, in between is a thinner stream in a dry bed. */
  fresh?: number
  /** Marks where the flow stopped. Set it on one ribbon per failed table. */
  broken?: boolean
  /** No moving dots, for when there are many ribbons. */
  still?: boolean
}

const DOTS = [
  { size: 0, gap: 39.9, seconds: 4.2 },
  { size: 2.5, gap: 29.9, seconds: 3.1 },
  { size: 0, gap: 39.9, seconds: 5 },
]

/** Data flowing between two tiles. An SVG group, so draw it inside the canvas's own <svg>. */
export function Ribbon({ line, width, fromStage, toStage, toFailed = false, fresh = 1, broken = false, still = false }: Props) {
  const gradient = useId()
  const path = curve(line)
  const wet = width * fresh
  const lanes = still || !fresh ? 0 : wet > 16 ? 3 : wet > 8 ? 2 : 1
  const spread = lanes === 3 ? [-wet / 3.5, 0, wet / 3.5] : lanes === 2 ? [-wet / 5, wet / 5] : [0]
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
      {DOTS.slice(0, lanes).map(({ size, gap, seconds }, i) => (
        <path key={i} className="drop" d={curve(line, spread[i])} strokeWidth={size || Math.min(5, 2.5 + wet / 10)} strokeDasharray={`0.1 ${gap}`} style={{ animationDuration: `${seconds}s` }} />
      ))}
      {broken && <path className="break" d="M-7-7 7 7M7-7-7 7" transform={`translate(${stop.x} ${stop.y})`} />}
    </g>
  )
}

/** Ribbon width for a table's row count: ten times the rows adds four units. Unknown counts get a thin ribbon. */
export const ribbonWidth = (rows?: number) => (rows ? Math.max(3, Math.min(24, (Math.log10(Math.max(rows, 10)) - 1) * 4)) : 5)
