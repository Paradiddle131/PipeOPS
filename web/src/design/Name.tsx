/** A name under a tile. Long names break after a separator, not inside a word. */
export function Name({ children }: { children: string }) {
  return <span className="name">{breakable(children)}</span>
}

export const breakable = (name: string) =>
  name.split(/(?<=[_./-])/).map((part, i) => (
    <span key={i}>
      {part}
      <wbr />
    </span>
  ))
