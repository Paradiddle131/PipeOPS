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
}

/** What a tap opens: one line about one thing, at the bottom edge. */
export function Card({ name, state, stage, status = 'ok', action }: Props) {
  return (
    <section className="card" aria-live="polite" data-stage={stage} data-status={status}>
      <i className="swatch" />
      <div>
        <strong>{breakable(name)}</strong>
        <p>{state}</p>
      </div>
      {action}
    </section>
  )
}
