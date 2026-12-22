import type { Stage } from './shapes'

/** The tinted area behind one stage. */
export function Region({ stage }: { stage: Stage }) {
  return <div className="region" data-stage={stage} />
}

/** A stage's name. Draw it above the ribbons, so none of them crosses it. */
export function StageTitle({ stage, children }: { stage: Stage; children: string }) {
  return (
    <b className="stage-title" data-stage={stage}>
      {children}
    </b>
  )
}
