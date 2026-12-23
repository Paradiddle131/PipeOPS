import { AppWindow, Sigma, Table2 } from 'lucide-react';
import { Fragment, useState } from 'react';
import type { Inside, Tile } from '../graph/types.ts';
import { Hint } from './Hint.tsx';
import { Prose } from './Prose.tsx';
import { Wrong } from './Wrong.tsx';
import { plural } from './Tips.tsx';

const FEW = 6;
/** So many of those with something wrong are named at once. */
const MOST = 12;
const show = (el: HTMLElement | null) => void el?.scrollIntoView({ block: 'nearest' });

/** The pages or metrics of a dashboard, or the tables of a source system. What is wrong comes first. A press lights what one of them reads or fills. */
export function Parts({
  tile,
  open,
  nameOf,
  onPart,
  now,
}: {
  tile: Tile;
  open: string | null;
  nameOf: (table: string) => string;
  onPart: (name: string | null) => void;
  /** Not in a past run. */
  now: boolean;
}) {
  const [all, setAll] = useState(false);
  /** The worst has the lowest number. */
  const wrong = ({ name }: Inside) => {
    if (!now || tile.waits?.in?.has(name)) return now ? -1 : Infinity;
    const at = tile.touched?.findIndex((t) => t.in?.has(name)) ?? -1;
    return at < 0 ? Infinity : at;
  };
  const parts = [...(tile.node!.parts ?? [])].sort((a, b) =>
    wrong(a) < wrong(b) ? -1 : +(wrong(a) > wrong(b)),
  );
  const most = Math.max(FEW, Math.min(MOST, parts.filter((p) => wrong(p) < Infinity).length));
  // one that was looked for is there too
  const shown = all || parts.length <= most + 1 ? parts : parts.filter((p, i) => i < most || p.name === open);
  if (!parts.length) return null;
  const usual = tile.stage === 'source' ? Table2 : AppWindow;
  const says = ({ tables = [], source_unknown }: Inside) => (
    <>
      {tables.slice(0, 5).map((t) => (
        <span key={t}>{nameOf(t)}</span>
      ))}
      {tables.length > 5 && <span>and {plural(tables.length - 5, 'more table')}</span>}
      {source_unknown && <span>{tables.length ? 'And something' : 'Shows something'} nobody named</span>}
    </>
  );
  return (
    <div className="columns parts">
      {shown.map((p, i) => {
        const Icon = p.metric ? Sigma : usual;
        return (
          <Fragment key={i}>
            <Hint
              side="top"
              tip={
                <>
                  <b>{p.name}</b>
                  {p.description && <span>{p.description}</span>}
                  {p.formula && <code>{p.formula}</code>}
                  {says(p)}
                </>
              }
            >
              <button
                className={p.source_unknown ? 'unsure' : undefined}
                disabled={!p.tables}
                aria-pressed={open === p.name}
                onClick={() => onPart(open === p.name ? null : p.name)}
              >
                <Icon size={14} />
                {p.name}
                {now && <Wrong tile={tile} name={p.name} />}
              </button>
            </Hint>
            {p.metric && p.name === open && (
              <div className="defined" ref={show}>
                {p.description && (
                  <p className="facts">
                    <Prose text={p.description} />
                  </p>
                )}
                {p.formula && <code>{p.formula}</code>}
              </div>
            )}
          </Fragment>
        );
      })}
      {shown.length < parts.length && (
        <button className="rest" onClick={() => setAll(true)}>
          +{parts.length - shown.length} more
        </button>
      )}
    </div>
  );
}
