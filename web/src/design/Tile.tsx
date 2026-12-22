import { useId } from 'react'
import { Badge } from './Badge'
import { Icon, type IconSource } from './icons'
import { Name } from './Name'
import { grow, outline, type Stage, type Status, STATUS_WORD, TILE } from './shapes'

const RUNS = 7
const MAX_DASHES = 12

/** The fields of a graph.json node that a tile draws. */
export interface TileNode extends IconSource {
  id: string
  name: string
  stage: Stage
  status: Status
  sensitivity_inherited: string
  history?: { at: string; state: string; duration_s?: number }[]
  tests_run?: number
  tests_failed?: number
}

interface Props {
  node: TileNode
  picked?: boolean
  onPick?: (id: string) => void
}

/** One table, source or delivery. Fills the box it is given, which should be TILE units square. */
export function Tile({ node, picked = false, onPick }: Props) {
  const shape = outline(node.stage)
  const clip = useId()
  const ran = node.tests_run ?? 0
  const failed = node.tests_failed ?? 0
  const dashes = Math.min(ran, MAX_DASHES)
  // A folded ring still shows every failure it has room for, and never hides the only one.
  const red = failed ? Math.min(dashes, Math.max(1, Math.round((failed / ran) * dashes))) : 0
  const runs = (node.history ?? []).slice(-RUNS).map((run) => run.duration_s ?? 0)
  const longest = Math.max(...runs, 0.001)
  const bars = runs.length > 1
  const locked = node.sensitivity_inherited === 'confidential' || node.sensitivity_inherited === 'secret'
  const state = failed ? `${STATUS_WORD[node.status]}, ${failed} of ${ran} tests` : STATUS_WORD[node.status]

  return (
    <button
      type="button"
      className="tile"
      data-stage={node.stage}
      data-status={node.status}
      aria-pressed={picked}
      aria-label={`${node.name}, ${state}${locked ? `, ${node.sensitivity_inherited}` : ''}`}
      title={node.name}
      onClick={(event) => {
        event.stopPropagation()
        onPick?.(node.id)
      }}
    >
      <svg viewBox={`0 0 ${TILE} ${TILE}`} aria-hidden="true">
        <path className="halo" d={shape} transform={grow(1.32)} />
        {Array.from({ length: dashes }, (_, i) => (
          <path
            key={i}
            className={i < red ? 'test bad' : 'test'}
            d={shape}
            pathLength={dashes * 10}
            strokeDasharray={`6.5 ${dashes * 10 - 6.5}`}
            strokeDashoffset={-i * 10}
            transform={grow(1.17)}
          />
        ))}
        <path className="body" d={shape} />
        <clipPath id={clip}>
          <path d={shape} />
        </clipPath>
        <rect className="shade" y="56" width={TILE} height="28" clipPath={`url(#${clip})`} />
        <g transform={bars ? 'translate(25 14) scale(1.42)' : 'translate(22 22) scale(1.67)'}>
          <Icon node={node} />
        </g>
        {bars &&
          runs.map((run, i) => {
            const height = 2 + 15 * (run / longest)
            return (
              <rect
                key={i}
                className={i === runs.length - 1 ? 'bar now' : 'bar'}
                x={56.6 - (runs.length - 1 - i) * 5.6}
                y={76 - height}
                width="4"
                height={height}
                rx="1"
              />
            )
          })}
        {node.status === 'failed' && <Badge kind="failed" x={74} y={10} />}
        {node.status === 'stale' && <Badge kind="late" x={74} y={10} />}
        {locked && <Badge kind="locked" x={10} y={10} />}
      </svg>{' '}
      <Name>{node.name}</Name>
    </button>
  )
}
