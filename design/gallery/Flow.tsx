import { useEffect, useState } from 'react'
import { Card, isDry, Region, Ribbon, ribbonWidth, STAGES, StageTitle, STATUS_WORD, Tile, TILE, type TileNode } from '../../web/src/design'
import { LINKS, PLATFORM } from './nodes'

const ALONG = 260
const ACROSS = 180
const EDGE = 6

const byId = new Map(PLATFORM.map(([node, across]) => [node.id, { node, across, step: STAGES.findIndex(([stage]) => stage === node.stage) }]))

function pathThrough(id: string) {
  const on = new Set([id])
  for (const [a, b] of [[0, 1], [1, 0]] as const) {
    const seen = new Set([id])
    for (const at of seen) for (const link of LINKS) if (link[a] === at) seen.add(link[b])
    for (const x of seen) on.add(x)
  }
  return on
}

const says = (node: TileNode) => `${STATUS_WORD[node.status]}${node.tests_failed ? `, ${node.tests_failed} of ${node.tests_run} tests` : ''}`

/** The marks put together at a fixed layout, turned downward on a tall screen. The app has the real canvas. */
export function Flow() {
  const [screen, setScreen] = useState({ width: innerWidth, height: innerHeight })
  const [picked, setPicked] = useState<string>()
  const [hovered, setHovered] = useState<{ node: TileNode; x: number; y: number }>()
  useEffect(() => {
    const read = () => setScreen({ width: innerWidth, height: innerHeight })
    addEventListener('resize', read)
    return () => removeEventListener('resize', read)
  }, [])

  const down = screen.height > screen.width
  const long = ALONG * STAGES.length
  const wide = ACROSS * 4 + 60
  const [width, height] = down ? [wide, long] : [long, wide]
  const zoom = Math.min((screen.width - 16) / width, (screen.height - 100) / height)
  const place = (step: number, across: number) => {
    const along = ALONG * step + (ALONG - TILE) / 2 + (down ? 14 : 0)
    const side = wide / 2 + across * ACROSS - TILE / 2 + (down ? 0 : 14)
    return down ? { x: side, y: along } : { x: along, y: side }
  }
  const on = picked === undefined ? undefined : pathThrough(picked)
  const fades = (...ids: string[]) => `fades${on && ids.every((id) => on.has(id)) ? ' on' : ''}`
  const chosen = picked === undefined ? undefined : byId.get(picked)?.node
  const crossed = new Set<string>()

  return (
    <main data-canvas className={on ? 'canvas lit' : 'canvas'} onClick={() => setPicked(undefined)}>
      <h1 className="unseen">A small platform with one failure</h1>
      <div className="world" style={{ width, height, transform: `translate(${(screen.width - width * zoom) / 2}px, 10px) scale(${zoom})`, '--z': zoom } as React.CSSProperties}>
        {STAGES.map(([stage], i) => (
          <div key={stage} className="at" style={down ? { top: ALONG * i + 8, width, height: ALONG - 16 } : { left: ALONG * i + 8, width: ALONG - 16, height }}><Region stage={stage} /></div>
        ))}
        <svg className="at" width={width} height={height} aria-hidden="true">
          {LINKS.map(([from, to, rows]) => {
            const a = byId.get(from)!
            const b = byId.get(to)!
            const p = place(a.step, a.across)
            const q = place(b.step, b.across)
            const broken = a.node.status === 'failed' && !crossed.has(from) && !!crossed.add(from)
            const line = down
              ? { from: { x: p.x + TILE / 2, y: p.y + TILE - EDGE }, to: { x: q.x + TILE / 2, y: q.y + EDGE }, down }
              : { from: { x: p.x + TILE - EDGE, y: p.y + TILE / 2 }, to: { x: q.x + EDGE, y: q.y + TILE / 2 } }
            return <g key={from + to} className={fades(from, to)}><Ribbon line={line} width={ribbonWidth(rows)} fromStage={a.node.stage} toStage={b.node.stage} toFailed={b.node.status === 'failed'} fresh={isDry(a.node.status) ? 0 : 1} broken={broken} /></g>
          })}
        </svg>
        {PLATFORM.map(([node, across]) => {
          const { x, y } = place(byId.get(node.id)!.step, across)
          return <div key={node.id} className={`at ${fades(node.id)}`} style={{ left: x, top: y, width: TILE, height: TILE }} onMouseEnter={(event) => { const box = event.currentTarget.getBoundingClientRect(); setHovered({ node, x: Math.min(box.right + 8, innerWidth - 220), y: Math.min(box.bottom + 8, innerHeight - 70) }) }} onMouseLeave={() => setHovered(undefined)}><Tile node={node} picked={picked === node.id} onPick={setPicked} /></div>
        })}
        {STAGES.map(([stage, label], i) => (
          <div key={stage} className="at" style={down ? { left: 24, top: ALONG * i + 26 } : { left: ALONG * i + 34, top: 28 }}><StageTitle stage={stage}>{label}</StageTitle></div>
        ))}
      </div>
      {chosen && <Card name={chosen.name} stage={chosen.stage} status={chosen.status} state={says(chosen)} />}
      {hovered && hovered.node !== chosen && <Card near={hovered} name={hovered.node.name} stage={hovered.node.stage} status={hovered.node.status} state={says(hovered.node)} />}
    </main>
  )
}
