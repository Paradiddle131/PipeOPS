import { Lock } from 'lucide-react';
import { useLayoutEffect, useRef } from 'react';
import type { Box } from '../canvas/layout.ts';
import { STAGE_LABEL, STATUS_LABEL, STATUSES, type Status, type Tile } from '../graph/types.ts';
import { ago } from './ago.ts';
import { STATUS_ICON } from './icons.ts';

export const plural = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString('en')} ${n === 1 ? one : many}`;
const short = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 });

/** How many tables are in each state, worst first. */
export function Counts({ tiles, of }: { tiles?: Tile[]; of?: Map<Status, number> }) {
  const counts = of ?? new Map<Status, number>();
  for (const t of tiles ?? []) counts.set(t.status, (counts.get(t.status) ?? 0) + 1);
  return (
    <span className="counts">
      {STATUSES.filter((s) => counts.get(s)).map((s) => (
        <State key={s} status={s}>
          {counts.get(s)!.toLocaleString('en')} {STATUS_LABEL[s].toLowerCase()}
        </State>
      ))}
    </span>
  );
}

function State({ status, children }: { status: Status; children: React.ReactNode }) {
  const Icon = STATUS_ICON[status];
  return (
    <span className={`state ${status}`}>
      <Icon size={15} />
      <span>{children}</span>
    </span>
  );
}

/** The facts about one table that fit in a glance. */
export function TableFacts({ tile }: { tile: Tile }) {
  const { node, tests, failedTests, status } = tile;
  const facts = [
    node?.rows !== undefined && `${short.format(node.rows)} rows`,
    node?.last_run_at && `ran ${ago(node.last_run_at, Date.now())}`,
  ].filter(Boolean);
  return (
    <>
      <State status={status}>
        {STATUS_LABEL[status]}
        {tests > 0 &&
          (failedTests ? `, ${failedTests} of ${plural(tests, 'test')}` : `, ${plural(tests, 'test')}`)}
      </State>
      {node?.status_reason && <span>{node.status_reason}</span>}
      <span>
        Reads from {tile.fed.toLocaleString('en')}, read by {tile.feeds.toLocaleString('en')}
      </span>
      {facts.length > 0 && <span>{facts.join(', ')}</span>}
      {node?.domain_guessed && <span>{tile.domain}, but that is a guess</span>}
      {tile.guarded && (
        <span className="state">
          <Lock size={14} />
          {node?.restricted ? 'Contents hidden' : node?.sensitivity_inherited}
        </span>
      )}
    </>
  );
}

/** What a hover or a long press on a tile shows, beside that tile and always inside the window. */
export function TileTip({ tile, at }: { tile: Tile; at: Box }) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const { offsetWidth: w, offsetHeight: h, style } = box.current!;
    const gap = at.size / 2 + 12;
    const right = at.x + gap + w < innerWidth - 8;
    const left = at.x - gap - w > 8;
    const inside = (n: number, most: number) => Math.max(8, Math.min(most - 8, n));
    const x = right ? at.x + gap : left ? at.x - gap - w : inside(at.x - w / 2, innerWidth - w);
    const y = right || left ? at.y - h / 2 : at.y - gap - h > 8 ? at.y - gap - h : at.y + gap;
    style.translate = `${x}px ${inside(y, innerHeight - h)}px`;
  }, [at.x, at.y]);
  const { more, name, stage, domain } = tile;
  return (
    <div className="tip beside-tile" ref={box} role="status">
      <b>{name}</b>
      {more ? (
        <>
          {more.keys.length > 0 && (
            <span>
              {STAGE_LABEL[stage]}, {domain}
            </span>
          )}
          <Counts of={more.statuses} />
          <small>{more.keys.length ? 'Press to show them' : 'Press to fold this group'}</small>
        </>
      ) : (
        <TableFacts tile={tile} />
      )}
    </div>
  );
}
