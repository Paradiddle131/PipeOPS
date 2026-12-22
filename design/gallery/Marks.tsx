import { Boxes, ShoppingCart } from 'lucide-react'
import { useState } from 'react'
import { More, Ribbon, Stack, Tile } from '../../web/src/design'
import { STATES } from './nodes'

const RIBBONS = [
  { name: 'fresh', fresh: 1 }, { name: 'half fresh', fresh: 0.5 }, { name: 'stopped at a failure', fresh: 0, broken: true }, { name: 'thin', fresh: 1, width: 2 },
]

/** Every mark in every state, side by side. */
export function Marks() {
  const [picked, setPicked] = useState<string>()
  const props = (id: string) => ({ picked: picked === id, onPick: setPicked })
  return (
    <main className="marks">
      <h1>PipeOPS marks</h1>
      <div className="grid">
        {STATES.map((node) => (
          <div className="cell" key={node.id}><Tile node={node} {...props(node.id)} /></div>
        ))}
        <div className="cell"><Stack id="s1" name="sales" stage="staging" count={28} failed={0} fresh={1} icon={ShoppingCart} named {...props('s1')} /></div>
        <div className="cell"><Stack id="s2" name="supply" stage="intermediate" count={140} failed={3} fresh={0.55} icon={Boxes} named {...props('s2')} /></div>
        <div className="cell"><Stack id="s3" name="returns" stage="output" count={2} failed={0} fresh={0} icon={Boxes} named {...props('s3')} /></div>
        <div className="cell"><More count={12} stage="staging" onOpen={() => setPicked(undefined)} /></div>
        <div className="cell"><More count={640} stage="output" onOpen={() => setPicked(undefined)} /></div>
      </div>
      <div className="grid wide">
        {RIBBONS.map(({ name, width = 8, ...ribbon }) => {
          const line = { from: { x: 0, y: 24 }, to: { x: 260, y: 60 } }
          return (
            <figure key={name}>
              <svg viewBox="0 0 260 84" role="img" aria-label={`Ribbon, ${name}`}><Ribbon line={line} width={width} fromStage="staging" toStage="intermediate" {...ribbon} /></svg>
              <figcaption>{name}</figcaption>
            </figure>
          )
        })}
      </div>
    </main>
  )
}
