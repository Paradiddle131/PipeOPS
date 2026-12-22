import type { LucideIcon } from 'lucide-react'
import { useId } from 'react'
import { Badge } from './Badge'
import { grow, outline, type Stage, TILE } from './shapes'

interface Props {
  id: string
  name: string
  stage: Stage
  count: number
  failed: number
  /** Share of the tables with fresh data, from 0 to 1. The tile fills up to this level. */
  fresh: number
  icon: LucideIcon
  /** Write the name under the tile. In a grid only the first tile of a row needs it. */
  named?: boolean
  picked?: boolean
  onPick?: (id: string) => void
}

/** Many tables drawn as one tile, for when there is no room to show them one by one. */
export function Stack({ id, name, stage, count, failed, fresh, icon: Icon, named = false, picked = false, onPick }: Props) {
  const shape = outline(stage)
  const clip = useId()
  const things = stage === 'output' ? 'deliveries' : stage === 'source' ? 'sources' : 'tables'
  return (
    <button
      type="button"
      className="tile stack"
      data-stage={stage}
      aria-pressed={picked}
      aria-label={`${count} ${name} ${things}, ${failed} failed, ${Math.round(fresh * 100)}% fresh`}
      onClick={(event) => {
        event.stopPropagation()
        onPick?.(id)
      }}
    >
      <svg viewBox={`0 0 ${TILE} ${TILE}`} aria-hidden="true">
        <path className="halo" d={shape} transform={grow(1.22)} />
        <path className="under" d={shape} transform="translate(8 8)" />
        <path className="under" d={shape} transform="translate(4 4)" />
        <path className="empty" d={shape} />
        <clipPath id={clip}>
          <path d={shape} />
        </clipPath>
        <rect className="body" y={80 - 80 * fresh} width={TILE} height={TILE} clipPath={`url(#${clip})`} />
        <Icon className="icon" x="26" y="13" width="32" height="32" strokeWidth={2.2} />
        <text x="42" y="69">
          {count}
        </text>
        {failed > 0 && <Badge kind="failed" x={74} y={8} />}
      </svg>{' '}
      {named && <span className="name">{name}</span>}
    </button>
  )
}
