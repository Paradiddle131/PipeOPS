export type Stage = 'source' | 'raw' | 'staging' | 'intermediate' | 'mart' | 'output'
export type Status = 'ok' | 'failed' | 'blocked' | 'stale' | 'unknown'

export const STAGES: [Stage, string][] = [
  ['source', 'Sources'],
  ['raw', 'Raw'],
  ['staging', 'Bronze'],
  ['intermediate', 'Silver'],
  ['mart', 'Gold'],
  ['output', 'Delivered'],
]

export const STATUS_WORD: Record<Status, string> = {
  ok: 'healthy',
  failed: 'failed',
  blocked: 'waiting on a failure',
  stale: 'late',
  unknown: 'not known',
}

const CIRCLE = 'M42 4a38 38 0 1 1 0 76 38 38 0 0 1 0-76z'
const SQUARE = 'M22 4h40a18 18 0 0 1 18 18v40a18 18 0 0 1-18 18H22A18 18 0 0 1 4 62V22A18 18 0 0 1 22 4z'
const HEXAGON =
  'M26 5h32a9 9 0 0 1 7.8 4.5l14.5 28a9 9 0 0 1 0 9L65.8 74.5A9 9 0 0 1 58 79H26a9 9 0 0 1-7.8-4.5l-14.5-28a9 9 0 0 1 0-9l14.5-28A9 9 0 0 1 26 5z'

/** The outline says what a thing is: circle for a source, square for a table, hexagon for a delivery. */
export const outline = (stage: Stage) => (stage === 'source' ? CIRCLE : stage === 'output' ? HEXAGON : SQUARE)

/** The same three outlines around a name, with the middle at 0, 0: round ends, square corners, pointed ends. */
export function plate(stage: Stage, width: number, height: number): string {
  const [x, y] = [width / 2, height / 2]
  if (stage === 'output') {
    const tip = Math.min(y * 0.6, 18)
    return `M${tip - x} ${-y}H${x - tip}L${x} 0L${x - tip} ${y}H${tip - x}L${-x} 0z`
  }
  const r = stage === 'source' ? Math.min(y, 26) : 8
  const arc = (dx: number, dy: number) => `a${r} ${r} 0 0 1 ${dx * r} ${dy * r}`
  return `M${r - x} ${-y}H${x - r}${arc(1, 1)}V${y - r}${arc(-1, 1)}H${r - x}${arc(-1, -1)}V${r - y}${arc(1, -1)}z`
}

/** Ribbon width for a table's row count: ten times the rows adds one unit. Unknown counts get a thin ribbon. */
export const ribbonWidth = (rows?: number) => (rows ? Math.max(2, Math.min(8, Math.log10(Math.max(rows, 10)))) : 2)
