import { grow, outline, type Stage, TILE } from './shapes'

/** Ends a long group: "+12" on a tile, opening the rest on a tap. */
export function More({ count, stage, onOpen }: { count: number; stage: Stage; onOpen: () => void }) {
  const shape = outline(stage)
  return (
    <button
      type="button"
      className="tile more"
      data-stage={stage}
      aria-label={`+${count} more, show them`}
      title={`Show ${count} more`}
      onClick={(event) => {
        event.stopPropagation()
        onOpen()
      }}
    >
      <svg viewBox={`0 0 ${TILE} ${TILE}`} aria-hidden="true">
        <path className="halo" d={shape} transform={grow(1.22)} />
        <path className="edge" d={shape} />
        <text x="42" y="50">
          +{count}
        </text>
      </svg>
    </button>
  )
}
