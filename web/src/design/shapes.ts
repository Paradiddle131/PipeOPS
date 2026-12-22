export type Stage = 'source' | 'raw' | 'staging' | 'intermediate' | 'mart' | 'output'
export type Status = 'ok' | 'failed' | 'blocked' | 'stale' | 'unknown'

/** Tiles are this many canvas units wide and high. */
export const TILE = 84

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

/** True when no fresh data leaves the table. */
export const isDry = (status: Status) => status === 'failed' || status === 'blocked'

const CIRCLE = 'M42 4a38 38 0 1 1 0 76 38 38 0 0 1 0-76z'
const SQUARE = 'M22 4h40a18 18 0 0 1 18 18v40a18 18 0 0 1-18 18H22A18 18 0 0 1 4 62V22A18 18 0 0 1 22 4z'
const HEXAGON =
  'M26 5h32a9 9 0 0 1 7.8 4.5l14.5 28a9 9 0 0 1 0 9L65.8 74.5A9 9 0 0 1 58 79H26a9 9 0 0 1-7.8-4.5l-14.5-28a9 9 0 0 1 0-9l14.5-28A9 9 0 0 1 26 5z'

/** The outline says what a thing is: circle for a source, square for a table, hexagon for a delivery. */
export const outline = (stage: Stage) => (stage === 'source' ? CIRCLE : stage === 'output' ? HEXAGON : SQUARE)

/** Grows a drawing around the middle of the tile. */
export const grow = (by: number) => `translate(42 42) scale(${by}) translate(-42 -42)`
