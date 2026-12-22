import { ArrowLeft, ChartGantt, Maximize, Search } from 'lucide-react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { usePlace } from './address.ts';
import { slotsFor } from './canvas/layout.ts';
import { LineageCanvas, mapRoom } from './canvas/LineageCanvas.tsx';
import { readGraph } from './graph/load.ts';
import { STAGE_LABEL, STATUS_LABEL, type GraphFile, type Status, type View } from './graph/types.ts';
import {
  domainView,
  followView,
  pathThrough,
  platformView,
  reach,
  tilesOf,
  type Room,
} from './graph/views.ts';
import { TableCard } from './panels/Cards.tsx';
import { Finder } from './panels/Finder.tsx';
import { Health } from './panels/Health.tsx';
import { Hint } from './panels/Hint.tsx';
import { Steps } from './panels/Steps.tsx';
import { plural } from './panels/Tips.tsx';
import { markOf, type OnMap } from './trace/paint.ts';
import { Runs } from './trace/Runs.tsx';
import { Strip } from './trace/Strip.tsx';
import { timeline, walkAlong } from './trace/timeline.ts';
import { StepCard } from './trace/Work.tsx';
import { useRuns } from './trace/useRuns.ts';

interface Source {
  id: string;
  name: string;
  /** Its runs are in a folder next to it. */
  runs?: true;
}
interface Loaded {
  id: string;
  all: View;
}
/** Tables shown per stage of one domain before the rest folds away. */
const SLOTS = { wide: 10, phone: 6 };
const NONE: ReadonlyMap<string, number> = new Map();
const isWide = () => innerWidth >= 760;
const isTall = () => innerHeight > innerWidth;
/** What the controls leave for a run along time. */
const timeRoom = (wide: boolean, high: number) => ({
  width: innerWidth - (wide ? 48 : 16),
  height: high - 100 - (wide ? 92 : 132),
});

async function readJson<T>(path: string): Promise<T> {
  const answer = await fetch(path);
  // some servers answer a missing file with a web page, which is not JSON either
  const content = answer.ok ? await answer.json().catch(() => null) : null;
  if (!content) throw new Error(`${path} could not be read. Check that the file exists and is a graph.`);
  return content;
}

export function App() {
  const { place, go, back } = usePlace();
  const [sources, setSources] = useState<Source[]>([]);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [filter, setFilter] = useState<Set<Status>>(new Set());
  const [finding, setFinding] = useState(false);
  const [opened, setOpened] = useState({ scope: '', cells: NONE, turned: null as string | null });
  const [fitted, setFitted] = useState(0);
  const [wide, setWide] = useState(isWide);
  const [tall, setTall] = useState(isTall);
  const [high, setHigh] = useState(innerHeight);

  useEffect(() => {
    const measure = () => {
      setWide(isWide());
      setTall(isTall());
      setHigh(innerHeight);
    };
    addEventListener('resize', measure);
    readJson<Source[]>('./graphs/index.json').then(setSources, (e: Error) => setProblem(e.message));
    return () => removeEventListener('resize', measure);
  }, []);

  const wanted = place.graph || sources[0]?.id;
  useEffect(() => {
    if (!wanted) return;
    let current = true;
    setProblem(null);
    readJson<GraphFile>(`./graphs/${encodeURIComponent(wanted)}.json`).then(
      (file) => current && setLoaded({ id: wanted, all: readGraph(file) }),
      (e: Error) => current && setProblem(e.message),
    );
    return () => void (current = false);
  }, [wanted]);

  const all = loaded?.id === wanted ? loaded?.all : undefined;
  const { domain, table, before, after } = place;
  const follow = place.follow && !!table && !!all?.byKey.has(table);
  const inDomain = !!domain && !!all?.tiles.some((t) => t.domain === domain);
  const { runs, run, trace } = useRuns(sources.find((s) => s.id === wanted)?.runs && wanted, place.run);
  const [moment, setMoment] = useState<{ run: string; at: number | null }>({ run: '', at: null });
  const head = moment.run === run?.id ? moment.at : null;
  const along = place.along && !!trace && !!all;
  const scope = [wanted, follow ? `${table} ${before} ${after}` : inDomain ? domain : '', wide].join('|');
  const openedIn = along ? run!.id : scope;
  const { cells, turned } = opened.scope === openedIn ? opened : { cells: NONE, turned: null };

  const domains = useMemo(() => new Set(all?.tiles.map((t) => t.domain)).size, [all]);
  const slots =
    follow || inDomain
      ? SLOTS[wide ? 'wide' : 'phone']
      : slotsFor(domains, mapRoom({ width: innerWidth, height: high }));
  const build = useMemo(() => {
    if (!all) return null;
    return (pinned: string | null) => {
      const room: Room = { slots, opened: cells, first: filter, pinned };
      if (follow) return followView(all, table!, before, after, room);
      return inDomain ? domainView(all, domain!, room) : platformView(all, room);
    };
  }, [all, scope, cells, filter, slots]);
  const plain = useMemo(() => build && build(null), [build]);
  // a table found by name may be folded away, and then takes the last place in its group
  const lost = table && plain && !plain.byKey.has(table) && all!.byKey.has(table) ? table : null;
  const map = useMemo(() => (lost ? build!(lost) : plain), [build, plain, lost]);
  const timed = useMemo(
    () => (along ? timeline(trace, all, timeRoom(wide, high), cells) : null),
    [along, trace, all, wide, high, cells],
  );
  const view = timed?.view ?? map;
  const onMap = useMemo((): OnMap | null => {
    if (!run) return null;
    const slow = trace ? [...run.visits.values()].filter((v) => trace.slow.has(v.span)) : [];
    return { run, head, slow: new Set(slow.map((v) => v.node)) };
  }, [run, trace, head]);
  const stageOf = useCallback((node: string) => all?.tiles[all.byKey.get(node)!]?.stage, [all]);

  const selected = (table && view?.byKey.get(table)) ?? null;
  const picked = view && selected !== null && selected !== '' ? view.tiles[selected] : null;
  const card = picked && !picked.more ? picked : null;
  const lit = useMemo(() => {
    if (!card || (follow && !timed)) return null;
    if (!timed) return tilesOf(view!, pathThrough(all!, card.key));
    return new Set([...reach(view!, card.index, 'in').keys(), ...reach(view!, card.index, 'out').keys()]);
  }, [view, card?.key, follow]);
  const hits = useMemo(() => {
    if (!view || !filter.size) return null;
    const passes = view.tiles.filter((t) => {
      const mark = onMap && !timed ? markOf(onMap, t) : null;
      if (mark) return !mark.absent && filter.has(mark.status);
      return t.more ? [...filter].some((s) => t.more!.statuses.has(s)) : filter.has(t.status);
    });
    return new Set(passes.map((t) => t.index));
  }, [view, filter, onMap]);
  const counted = useMemo(() => {
    if (!all) return [];
    if (!onMap) return all.tiles.filter((t) => !inDomain || t.domain === domain);
    const ran = all.tiles.map((t) => ({ ...t, ...markOf(onMap, t) }));
    return ran.filter((t) => !t.absent);
  }, [all, inDomain, domain, onMap]);
  const steps = useMemo(() => {
    const sizes = (way: 'in' | 'out') => {
      const found: number[] = [];
      for (const depth of reach(all!, all!.byKey.get(table!)!, way).values())
        if (depth) found[depth - 1] = (found[depth - 1] ?? 0) + 1;
      return found;
    };
    return follow ? { before: sizes('in'), after: sizes('out') } : null;
  }, [all, follow, follow && table]);

  /** Shows more of some cells, or folds them again once nothing is left to show. */
  const turn = (names: string[], fold: boolean) => {
    const next = new Map(cells);
    for (const name of names)
      if (fold) next.delete(name);
      else next.set(name, (next.get(name) ?? 0) + 1);
    setOpened({ scope: openedIn, cells: next, turned: names.length === 1 ? names[0] : null });
  };
  const turnStage = (column: number) => {
    const folded = view!.tiles.filter((t) => t.more && t.column === column);
    const left = folded.filter((t) => t.more!.keys.length);
    turn(
      (left.length ? left : folded).map((t) => t.cell),
      !left.length,
    );
  };
  const pick = (key: string | null) => go({ table: key }, !!key && follow);
  const open = (index: number) => {
    const t = view!.tiles[index];
    if (t.more) {
      turn([t.cell], !t.more.keys.length);
      if (t.index === selected) go({ table: t.more.keys[0] ?? null });
    } else if (timed) pick(t.key);
    else if (!(follow && t.key === table)) go({ table: t.key, follow: true, before: 2, after: 2 }, true);
  };
  const find = (key: string) => {
    setFinding(false);
    const t = all!.tiles[all!.byKey.get(key)!];
    go({ table: key, domain: inDomain ? t.domain : null }, true);
  };

  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      const at = e.target as HTMLElement;
      if (!view || finding || at.closest('input, select')) return;
      const onMap = at === document.body || !!at.closest('.stage');
      if (e.key === '/') {
        e.preventDefault();
        setFinding(true);
      } else if (e.key === 'Escape') {
        if (place.runs || ((follow || !picked) && !(run && !timed && !follow))) back();
        else if (!picked) go({ run: null });
        else pick(null);
      } else if (e.key === 'Enter' && onMap && picked) open(picked.index);
      else if (e.key.startsWith('Arrow') && onMap) {
        e.preventDefault();
        const next = timed
          ? walkAlong(timed, picked?.index ?? null, e.key)
          : walk(view, picked?.index ?? null, e.key, innerHeight > innerWidth);
        if (next !== null) go({ table: view.tiles[next].key });
      }
    };
    addEventListener('keydown', press);
    return () => removeEventListener('keydown', press);
  });

  const inset = useMemo(() => {
    const lanes = view?.kind === 'lanes';
    const low = run ? (wide ? 92 : 132) : 76;
    if (timed)
      return {
        top: 100,
        right: wide && card ? 336 : wide ? 24 : 8,
        bottom: !wide && card ? 430 : low,
        left: wide ? 24 : 8,
      };
    if (!wide) return { top: follow ? 74 : lanes ? 122 : 88, right: 6, bottom: card ? 284 : low, left: 6 };
    return {
      top: follow ? 76 : lanes && tall ? 136 : 100,
      right: card ? 336 : 24,
      bottom: low,
      left: lanes && !tall ? 134 : 24,
    };
  }, [wide, tall, follow, !!card, view?.kind, !!run]);

  if (problem) return <p className="notice">{problem}</p>;
  return (
    <main>
      {view ? (
        <LineageCanvas
          key={loaded!.id}
          {...{ view, all: all!, scope, lit, hits, turned, inset, fitted }}
          time={timed?.picture ?? null}
          run={onMap}
          selected={picked?.index ?? null}
          onDomain={(d) => go({ domain: d, table: null, follow: false }, true)}
          onStage={turnStage}
          onPick={(i) => pick(i === null ? (follow ? table : null) : view.tiles[i].key)}
          onOpen={open}
        />
      ) : (
        <p className="notice">Drawing the platform…</p>
      )}
      <p className="unseen" aria-live="polite">
        {picked &&
          `${picked.name}, ${STAGE_LABEL[picked.stage]}${
            card ? `, ${STATUS_LABEL[card.status]}, reads from ${card.fed}, read by ${card.feeds}` : ''
          }`}
      </p>
      {place.runs && runs.length > 0 && (
        <Runs
          {...{ runs, stageOf }}
          slots={wide ? 8 : 3}
          onRun={(id) => go({ runs: false, run: id, along: true }, true)}
        />
      )}
      <div className="top">
        {(follow || inDomain || place.runs) && (
          <Hint tip="Back to where you came from (Esc)">
            <button
              className="pill back"
              onClick={back}
              aria-label={follow || !inDomain ? 'Back' : `${domain}, go back`}
            >
              <ArrowLeft size={18} />
              <span className={follow ? 'wide-only' : ''}>{follow || !inDomain ? 'Back' : domain}</span>
            </button>
          </Hint>
        )}
        {steps && !timed && (
          <>
            <Steps label="before" value={before} sizes={steps.before} onChange={(n) => go({ before: n })} />
            <Steps label="after" value={after} sizes={steps.after} onChange={(n) => go({ after: n })} />
          </>
        )}
        {(!follow || timed) && !place.runs && all && (
          <Health tiles={counted} chosen={filter} onChange={setFilter} />
        )}
        <span className="gap" />
        <Hint tip="Find a table by name, domain, layer or state (/)">
          <button className="pill square" aria-label="Find a table" onClick={() => setFinding(true)}>
            <Search size={19} />
          </button>
        </Hint>
      </div>
      {card && all && (
        <aside className="card" aria-label="Selected" key={card.key}>
          {!all.byKey.has(card.key) ? (
            <StepCard trace={trace!} id={card.key.split('#')[1]} onClose={() => pick(null)} />
          ) : (
            <TableCard
              {...{ runs, run, trace }}
              onRun={(id) => go({ run: id === run?.id ? null : id }, !run)}
              tile={all.tiles[all.byKey.get(card.key)!]}
              all={all}
              following={follow}
              onFollow={() => open(card.index)}
              onStep={(key) => (follow ? go({ table: key, follow: true }, true) : pick(key))}
              onClose={follow && !timed ? back : () => pick(null)}
            />
          )}
        </aside>
      )}
      {run && (wide || !card) && (
        <Strip
          {...{ run, along: !!timed, head, stageOf }}
          others={runs.filter((r) => r.name === run.name)}
          onHead={(at) => setMoment({ run: run.id, at })}
          onRun={(id) => go({ run: id })}
          onAlong={(next) =>
            go(
              { along: next, ...(next ? {} : { table: card && all!.byKey.has(card.key) ? table : null }) },
              next,
            )
          }
          onClose={() => go({ run: null, along: false })}
        />
      )}
      {!run && (wide || !card) && (
        <div className="dock">
          {sources.length > 1 && (
            <Hint
              tip={all ? `${plural(all.tiles.length, 'table')}. Press to open another platform` : ''}
              side="top"
            >
              <select
                className="pill"
                aria-label="Platform"
                value={wanted}
                onChange={(e) =>
                  go({ graph: e.target.value, domain: null, table: null, follow: false, runs: false }, true)
                }
              >
                {sources.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </Hint>
          )}
          {runs.length > 0 && !place.runs && (
            <Hint tip={`${plural(runs.length, 'run')}. Press to see them all`} side="top">
              <button className="pill" onClick={() => go({ runs: true, table: null }, true)}>
                <ChartGantt size={18} />
                Runs
              </button>
            </Hint>
          )}
          {!place.runs && (
            <Hint tip="Fit the whole map on the screen" side="top">
              <button
                className="pill square"
                aria-label="Fit everything"
                onClick={() => setFitted((n) => n + 1)}
              >
                <Maximize size={18} />
              </button>
            </Hint>
          )}
        </div>
      )}
      {all && <Finder open={finding} onOpenChange={setFinding} all={all} onFind={find} />}
    </main>
  );
}

/** Arrow keys follow the flow: with it, against it, and sideways between tables that share a neighbour. */
function walk(view: View, from: number | null, key: string, vertical: boolean): number | null {
  if (from === null) return (view.tiles.find((t) => t.status === 'failed') ?? view.tiles[0]).index;
  const turned: Record<string, string> = {
    ArrowDown: 'ArrowRight',
    ArrowUp: 'ArrowLeft',
    ArrowRight: 'ArrowDown',
    ArrowLeft: 'ArrowUp',
  };
  const way = vertical ? turned[key] : key;
  const t = view.tiles[from];
  if (way === 'ArrowRight') return t.out[0] ?? null;
  if (way === 'ArrowLeft') return t.in[0] ?? null;
  const beside = view.tiles.filter((o) => o.stage === t.stage).map((o) => o.index);
  const at = beside.indexOf(from) + (way === 'ArrowDown' ? 1 : -1);
  return beside[(at + beside.length) % beside.length];
}
