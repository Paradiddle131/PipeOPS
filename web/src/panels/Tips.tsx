import {
  CircleDashed,
  FlaskConical,
  Lock,
  LockOpen,
  Pencil,
  Plus,
  Unlink,
  type LucideIcon,
} from 'lucide-react';
import { Fragment, useLayoutEffect, useRef } from 'react';
import type { Block, Box } from '../canvas/layout.ts';
import { doing, short as called } from '../changes/words.ts';
import type { Takes } from '../columns/types.ts';
import { STAGE_LABEL, STATUS_LABEL, STATUSES, type Status, type Tile } from '../graph/types.ts';
import {
  amount,
  day,
  fewOf,
  holes,
  lacking,
  lasting,
  lateness,
  SHORT,
  SURE,
  wentWrong,
} from '../trace/words.ts';
import { lacks } from '../trace/carried.ts';
import { capital, closedLine, labelOf } from '../graph/filter.ts';
import { givenOf } from '../graph/names.ts';
import { ago } from './ago.ts';
import { instead, STATUS_ICON } from './icons.ts';
import { windowSize } from '../size.ts';

export const plural = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString('en')} ${n === 1 ? one : many}`;

/** Lets a long name break after its separators instead of inside a word. */
export const Name = ({ children }: { children: string }) =>
  children.split(/(?<=[_./-])|(?=\[)/).map((part, i) => (
    <Fragment key={i}>
      {part}
      <wbr />
    </Fragment>
  ));

/** The name of a table, with what the map leaves out of it paler. */
export function TableName({ of }: { of: Tile }) {
  const given = givenOf(of);
  return (
    <>
      {given && (
        <span className="given">
          <Name>{given}</Name>
        </span>
      )}
      <Name>{of.name.slice(given.length)}</Name>
    </>
  );
}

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

export function State({
  status,
  icon,
  children,
}: {
  status: Status;
  icon?: LucideIcon;
  children: React.ReactNode;
}) {
  const Icon = icon ?? STATUS_ICON[status];
  return (
    <span className={`state ${status}`}>
      <Icon size={15} />
      <span>{children}</span>
    </span>
  );
}

/** What dbt's own tests complain about is said as the reason. Of another one its name says most. */
const PLAIN = new Set(['not_null', 'unique', 'accepted_values', 'relationships']);

/** The test that failed by its name, or how many did. */
export function brokenTests({ node, tests, failedTests }: Tile): string | undefined {
  if (!failedTests) return;
  const all = [...(node?.tests ?? []), ...(node?.columns ?? []).flatMap((c) => c.tests ?? [])];
  const broken = all.filter((t) => t.state === 'fail');
  if (failedTests === 1 && broken.length === 1 && !PLAIN.has(broken[0].is)) return broken[0].is;
  return `${failedTests} of ${plural(tests, 'test')}`;
}

const takesIt = ({ names, unsure }: Takes) =>
  unsure
    ? 'May use this column. Nobody could tell which ones it reads'
    : names.length
      ? `Uses this column as ${fewOf(names)}`
      : 'Uses this column to choose rows';

/** Where the map stops at this table. */
function unknownEnds({ node, fed }: Tile): string[] {
  const said = [
    node?.source_unknown &&
      (fed ? 'Also shows something from a source nobody named' : 'Nobody named what fills it'),
    node?.unused_since
      ? `Nobody used it since ${day(Date.parse(node.unused_since))}, nor anything made from it`
      : node?.reads === 0
        ? 'Nobody has read it lately'
        : node?.reader_unknown && 'Nobody named who reads it',
  ];
  return said.filter((s): s is string => !!s);
}

/** The facts about one table that fit in a glance. */
export function TableFacts({ tile }: { tile: Tile }) {
  if (tile.turned?.added)
    return (
      <>
        <span className="state">
          <Plus size={14} />
          New with {called(tile.turned.change)}
        </span>
        <span>Reads from {tile.fed}</span>
      </>
    );
  const { node, tests, status } = tile;
  const wrong = instead(status, tile.odd, tile);
  const touch = lacks(tile);
  const facts = [
    node?.rows !== undefined && !tile.odd && `${SHORT.format(node.rows)} rows`,
    node?.files?.last_at &&
      `${plural(node.files.count, 'file')}, the newest ${ago(node.files.last_at, Date.now())}`,
    tile.busy ? 'being written now' : node?.last_run_at && `ran ${ago(node.last_run_at, Date.now())}`,
  ].filter(Boolean);
  return (
    <>
      {tile.takes && <span>{takesIt(tile.takes)}</span>}
      {tile.turned && <Turned tile={tile} />}
      <State status={status} icon={wrong?.Icon}>
        {wrong?.text ?? STATUS_LABEL[status]}
        {tests > 0 && !(wrong && tile.warnedTests) && `, ${brokenTests(tile) ?? plural(tests, 'test')}`}
      </State>
      {tile.problem ? (
        <>
          <span>{wentWrong(tile.problem)}</span>
          <span>{lasting(tile.problem)}</span>
        </>
      ) : tile.late ? (
        <>
          <span>{lateness(tile.late)}</span>
          <span>
            {SURE[tile.late.sure]}
            {tile.late.text}
          </span>
        </>
      ) : (
        node?.status_reason && <span>{node.status_reason}</span>
      )}
      {tile.gap && (
        <span>
          {!wrong && `${lacking(tile.gap)}: `}
          {holes(tile.gap)}
        </span>
      )}
      {touch && <span>From {touch.from.name}</span>}
      {tile.odd?.usual !== undefined && <span>{capital(amount(tile.odd))}</span>}
      {tile.warnings?.map((w) => (
        <span key={w.test}>{capital(w.text)}</span>
      ))}
      {tile.spoils && <span>Ends up in {fewOf(tile.spoils.map((t) => t.name))}</span>}
      <span>
        Reads from {tile.fed.toLocaleString('en')}, read by {tile.feeds.toLocaleString('en')}
      </span>
      {unknownEnds(tile).map((said) => (
        <span className="state" key={said}>
          <CircleDashed size={14} />
          <span>{said}</span>
        </span>
      ))}
      {facts.length > 0 && <span>{facts.join(', ')}</span>}
      {node?.domain_guessed && <span>{tile.domain}, but that is a guess</span>}
      {node?.stand_in && (
        <span className="state">
          <FlaskConical size={14} />
          <span>{node.stand_in}</span>
        </span>
      )}
      {tile.guarded && (
        <span className="state">
          <Lock size={14} />
          {node?.restricted ? closedLine(tile) : labelOf(tile)}
        </span>
      )}
      {node?.carries && (
        <span className="state">
          <LockOpen size={14} />
          Shows more than its label says
        </span>
      )}
    </>
  );
}

/** What the change on show does to it. */
function Turned({ tile: { turned } }: { tile: Tile }) {
  const { change, touch, breaks } = turned!;
  const lines = [
    ...(breaks ? [`Reads ${breaks}, which is taken away`] : []),
    ...(touch ? doing(touch, change) : []),
  ];
  return lines.map((text, i) => (
    <span className="state" key={text}>
      {!i && (breaks ? <Unlink size={14} /> : <Pencil size={14} />)}
      <span>{text}</span>
    </span>
  ));
}

/** Floats beside a place on the map, and always inside the window. */
export function Beside({ at, children }: { at: Box; children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const { offsetWidth: w, offsetHeight: h, style } = box.current!;
    const { width, height } = windowSize();
    const inside = (n: number, most: number) => Math.max(8, Math.min(most - 8, n));
    const [side, edge] = [at.width / 2 + 12, at.height / 2 + 12];
    const right = at.x + side + w < width - 8;
    const left = at.x - side - w > 8;
    const x = right ? at.x + side : left ? at.x - side - w : inside(at.x - w / 2, width - w);
    const y = right || left ? at.y - h / 2 : at.y - edge - h > 8 ? at.y - edge - h : at.y + edge;
    style.translate = `${x}px ${inside(y, height - h)}px`;
  }, [at.x, at.y]);
  return (
    <div className="tip beside-tile" ref={box} role="status">
      {children}
    </div>
  );
}

/** What a hover or a long press on a table shows. */
export function TileTip({ tile, at }: { tile: Tile; at: Box }) {
  const { more, name, stage, home: domain = tile.domain } = tile;
  return (
    <Beside at={at}>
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
    </Beside>
  );
}

/** The same for a whole group, as shown from far away. */
export function BlockTip({ block, tiles, at }: { block: Block; tiles: Tile[]; at: Box }) {
  return (
    <Beside at={at}>
      <b>
        {STAGE_LABEL[block.stage]}, {block.domain}
      </b>
      <Counts tiles={tiles.filter((t) => t.domain === block.domain && t.stage === block.stage)} />
      <small>Press to go there</small>
    </Beside>
  );
}
