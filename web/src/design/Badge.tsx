const MARK = {
  failed: 'M-5-5 5 5M5-5-5 5',
  late: 'M0-6v6l4 3',
  locked: 'M-4.5-1h9v6h-9z M-2.7-1v-2.5a2.7 2.7 0 0 1 5.4 0V-1',
}

/** A small round mark on a tile's corner, so a state never depends on colour alone. */
export function Badge({ kind, x, y }: { kind: keyof typeof MARK; x: number; y: number }) {
  return (
    <g className={kind === 'failed' ? 'badge bad' : 'badge'} transform={`translate(${x} ${y})`}>
      <circle r="14" />
      <path d={MARK[kind]} />
    </g>
  )
}
