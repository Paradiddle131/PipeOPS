import type { ReactNode } from 'react'
import { breakable } from './Name'
import type { Stage, Status } from './shapes'

interface Props {
  name: string
  /** One line in plain words, such as "failed, 2 of 9 tests". */
  state: string
  stage: Stage
  status?: Status
  /** At most one button. */
  action?: ReactNode
  /** Window position of a hovered tile's corner. Without it the card sits at the bottom edge. */
  near?: { x: number; y: number }
}

/** What a tap or a hover shows: one line about one thing. */
export function Card({ name, state, stage, status = 'ok', action, near }: Props) {
  return (
    <section className={near ? 'card near' : 'card'} style={near && { left: near.x, top: near.y }} aria-live="polite" data-stage={stage} data-status={status}>
      <i className="swatch" />
      <div>
        <strong>{breakable(name)}</strong>
        <p>{state}</p>
      </div>
      {action}
    </section>
  )
}
