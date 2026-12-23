import { ArrowLeft, ChartGantt, ChevronsUpDown, Maximize, Search, X } from 'lucide-react';
import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Crowd, widthFor } from './access/Crowd.tsx';
import { crowdOf } from './access/crowd.ts';
import { useAccess, withAccess } from './access/useAccess.ts';
import { usePlace, type As } from './address.ts';
import { isAdded, withAdded } from './changes/added.ts';
import { Bar } from './changes/Bar.tsx';
import { Before } from './changes/Before.tsx';
import { Waiting } from './changes/Waiting.tsx';
import { useChanges, withChanges } from './changes/useChanges.ts';
import { harms, settle } from './changes/words.ts';
import { Again } from './again/Again.tsx';
import { findPlan, planFor, planId, planView } from './again/plans.ts';
import type { Plan } from './again/types.ts';
import type { Painter } from './canvas/Painter.ts';
import {
  below as lowest,
  HEAD,
  isFlat,
  isTopped,
  isNarrow,
  layout,
  rowsFor,
  slotsFor,
  spread,
  TABLET,
  TALL,
  type Screen,
} from './canvas/layout.ts';
import { pageSlots } from './canvas/phone.ts';
import { LineageCanvas, mapRoom, TWICE } from './canvas/LineageCanvas.tsx';
import { PartCard } from './columns/Panels.tsx';
import { columnPath, keyOf, partOf, valuePath } from './columns/path.ts';
import { useColumns } from './columns/useColumns.ts';
import type { Asked } from './columns/types.ts';
import type { Within } from './columns/useNumbers.ts';
import { Way } from './columns/Way.tsx';
import { isIn, PICKS, type Picked } from './trace/words.ts';
import { doubt, reachOf, whichOf } from './columns/words.ts';
import { detailsFor, dress, readDetails, tells as speaks, writeDetails } from './graph/details.ts';
import { groupsFor, isGroup, isSort, ORDERS, regroup, sortsFor } from './graph/arrange.ts';
import {
  passes,
  runOnly,
  asksForLocks,
  OPEN,
  PERSONAL,
  asText,
  fromText,
  narrow,
  valuesOf,
  type Field,
  type Rule,
} from './graph/filter.ts';
import { readGraph } from './graph/load.ts';
import { builtTogether } from './graph/spent.ts';
import { STAGES, type GraphFile, type Stage, type Tile, type View } from './graph/types.ts';
import {
  between,
  followView,
  pathOf,
  pathThrough,
  plain as isPlain,
  platformView,
  reach,
  runView,
  stepByStep,
  tilesOf,
  type Room,
} from './graph/views.ts';
import { besides, walk, type Came } from './graph/walk.ts';
import { useFocus } from './focus.ts';
import { aloud } from './panels/aloud.ts';
import { TableCard } from './panels/Cards.tsx';
import { Arrange, Tell } from './panels/Arrange.tsx';
import { Finder } from './panels/Finder.tsx';
import { Grip, useKept } from './panels/Grip.tsx';
import { Health } from './panels/Health.tsx';
import { Hint } from './panels/Hint.tsx';
import { STATUS_ICON } from './panels/icons.ts';
import { Pull, usePull } from './panels/Pull.tsx';
import { Rules } from './panels/Rules.tsx';
import { Settings, useSize } from './panels/Settings.tsx';
import { Steps } from './panels/Steps.tsx';
import { Between } from './panels/Between.tsx';
import { plural } from './panels/Tips.tsx';
import { Divider, EVEN, shareIn, Tie } from './trace/Both.tsx';
import { markOf, type OnMap } from './trace/paint.ts';
import { isPast, pastId, readPast, versions } from './trace/past.ts';
import type { Cause, Gap, LateFile, Problem } from './trace/types.ts';
import { holdsOf } from './trace/holds.ts';
import { Holds } from './trace/Holds.tsx';
import { whomOf } from './trace/whom.ts';
import { useLastVisit } from './trace/lastVisit.ts';
import { Reason, Runs, type Left } from './trace/Runs.tsx';
import { isLost, tells, veil } from './views/veil.ts';
import { nameFor } from './views/name.ts';
import { Views, type Reader } from './panels/Views.tsx';
import { Strip } from './trace/Strip.tsx';
import { timeline, walkAlong } from './trace/timeline.ts';
import { StepCard } from './trace/Work.tsx';
import { Following } from './live/Following.tsx';
import { load, said, useLive } from './live/useLive.ts';
import { runOf } from './trace/load.ts';
import { useRuns } from './trace/useRuns.ts';
import { sides, windowSize } from './size.ts';

interface Source extends Reader {
  id: string;
  name: string;
  /** These are in a folder next to it. */
  runs?: true;
  /** Somebody keeps it up to date. */
  live?: true;
  columns?: true;
  values?: true;
  ask?: true;
  access?: true;
  changes?: true;
}
interface Chosen {
  all: View | undefined;
  table: string | null;
  centre: string | null;
  /** A page or chart of it, whose tables alone are lit. */
  page: string | null;
  filter: ReadonlySet<Picked>;
  /** The tables that are counted, as they are now or were in the run on show. */
  counted: Tile[];
}
interface Loaded {
  id: string;
  file: GraphFile;
}
/** Tables shown per stage, when there are no lanes, before the rest folds away. */
const SLOTS = { wide: 10, phone: 6 };
const NONE: ReadonlyMap<string, number> = new Map();
const NOTHING: ReadonlySet<string> = new Set();
const NONE_BEHIND: ReadonlyMap<string, string> = new Map();
/** Names in a hover before the rest is a number. */
const NAMED = 3;
const NO_RULES: Rule[] = [];
const NO_IDS: string[] = [];
const isState = (r: Rule) => r.field === 'status' && !r.not;
/** What the controls leave for a run along time, and for the map of its tables when that is above it. */
const timeRoom = (size: Screen, high: number, top: number, low: number) => ({
  width: size.width - (isNarrow(size) ? 16 : 48),
  height: high - top - low,
});
/** From this width on the rules for what is on show fit beside the counts. */
const INLINE = 1200;
/** Above the lower half. */
const BELOW = 40;
const partRoom = ({ width, height }: Screen) => ({ width: width - 48, height: Math.max(80, height - 116) });
/** Left free around it there, in pixels. */
const AIR = 24;
/** How wide the card is until someone drags it, and between which widths that can go. */
const CARD = { usual: 306, least: 260, most: 680 };
/** The map keeps at least this much beside the card. */
const MAP = 420;

async function readJson<T>(path: string): Promise<T> {
  const answer = await fetch(path);
  // some servers answer a missing file with a web page, which is not JSON either
  const content = answer.ok ? await answer.json().catch(() => null) : null;
  if (!content) throw new Error(`${path} could not be read. It is missing or not a graph.`);
  return content;
}

export function App() {
  const { place: written, go, back, cover } = usePlace();
  const [sources, setSources] = useState<Source[]>([]);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [finding, setFinding] = useState(false);
  /** The table, and maybe the column, in which a number is looked for. */
  const [within, setWithin] = useState<Within | null>(null);
  const finder = useRef<HTMLButtonElement>(null);
  const [opened, setOpened] = useState({ scope: '', cells: NONE, turned: null as string | null });
  const [fitted, setFitted] = useState(0);
  /** The map, or time, is not all on the screen. */
  const [mapLoose, setMapLoose] = useState(false);
  const [timeLoose, setTimeLoose] = useState(false);
  /** How the list of runs was left, for when someone comes back to it. */
  const left = useRef(new Map<string, Left>()).current;
  const [sized, resize] = useSize();
  const [size, setSize] = useState(windowSize);
  const high = size.height;
  const wide = !isNarrow(size);
  const flat = isFlat(size);
  const topped = isTopped(size);
  const top = flat ? HEAD.flat : HEAD.usual;
  const { left: safeLeft, right: safeRight } = sides();
  const tall = high > size.width;

  useEffect(() => {
    const measure = () => setSize(windowSize());
    addEventListener('resize', measure);
    readJson<Source[]>('./graphs/index.json').then(setSources, (e: Error) => setProblem(e.message));
    return () => removeEventListener('resize', measure);
  }, []);

  const wanted = written.graph || sources[0]?.id;
  const source = sources.find((s) => s.id === wanted);
  const { live, last } = useLive(source?.live && wanted);
  const known = sources.length > 0 && !(source?.live && !live);
  const version = live?.files.graph;
  const follows = source?.live;
  useEffect(() => {
    if (!wanted) return;
    const path = `./graphs/${encodeURIComponent(wanted)}.json`;
    setProblem(null);
    if (version) return load<GraphFile>(path, version, (file) => setLoaded({ id: wanted, file: file! }));
    let current = true;
    readJson<GraphFile>(path).then(
      (file) => current && setLoaded({ id: wanted, file }),
      (e: Error) => current && setProblem(follows ? 'Reading the platform for the first time' : e.message),
    );
    return () => void (current = false);
  }, [wanted, version, follows]);

  const opens = written.column || written.value ? null : written.run;
  const single = useRuns(known && source?.runs ? wanted : undefined, opens, live);
  const { made, runs, problems, late, gaps, odd, warnings, carried, plans, ready } = single;
  const seen = useLastVisit(wanted, made);
  /** Whether it went wrong since the last visit. */
  const isNew = (problem?: Problem) =>
    !!seen && !!problem && !problem.times[0].over && Date.parse(problem.times[0].since) > seen;
  const { access, ready: checked } = useAccess(known && source?.access ? wanted : undefined, live);
  const { changes, ready: compared } = useChanges(known && source?.changes ? wanted : undefined, live);
  // the runs know what will come late, and a map that opens before them would change under someone's eyes
  const all = useMemo(() => {
    if (!loaded || loaded.id !== wanted || !known || !ready || !checked || !compared) return undefined;
    const said = { runs, late, gaps: gaps.tables, odd, warnings, carried, problems };
    const graph = withChanges(readGraph(loaded.file, said), changes, runs);
    return access ? withAccess(graph, access) : graph;
  }, [
    loaded,
    wanted,
    known,
    ready,
    late,
    runs,
    gaps,
    odd,
    warnings,
    carried,
    problems,
    access,
    checked,
    changes,
    compared,
  ]);
  const veiled = useMemo(() => all && veil(all), [all]);
  /** What tables say beyond their name and state, as someone last chose it here. */
  const [usual, setUsual] = useKept('details', '');
  const told = written.show ?? usual;
  /** Where someone is, with codes turned back into the tables they stand for. */
  const place = useMemo(() => veiled?.find(written) ?? written, [veiled, written]);
  useEffect(() => {
    if (!veiled) return;
    cover.current = veiled.hide;
    // an address that still has the name of a secret table loses it
    go({ show: written.show ?? (usual || null) });
  }, [veiled]);
  useEffect(() => {
    const run = all && written.dag && runOf(runs, written.dag, written.dagRun);
    if (run) go({ run: run.id, as: 'both' });
  }, [all, runs, written.dag, written.dagRun]);
  const { table, before, after } = place;
  const wantedRun = place.column || place.value ? null : place.run;
  const {
    asked,
    columns,
    number: followedNumber,
    ask,
    add,
  } = useColumns(source, place.column, place.value, live);
  /** The number whose other day was put away. */
  const [alone, setAlone] = useState<string | null>(null);
  const number = useMemo(
    () =>
      followedNumber && followedNumber.id === alone
        ? { ...followedNumber, against: undefined }
        : followedNumber,
    [followedNumber, alone],
  );
  const followed = number ? keyOf(number.asked.table, number.asked.column) : columns && place.column;
  /** The column on show, once what it is made of is known. */
  const column = followed && all?.byKey.has(partOf(followed)[0]) ? followed : null;
  /** The table that is followed. Another one can be selected meanwhile. */
  const centre = !column && place.follow && all?.byKey.has(place.follow) ? place.follow : null;
  const follow = !!centre;
  const other = centre && place.to && all?.byKey.has(place.to) ? place.to : null;
  /** What lies between the two, both included. */
  const passage = useMemo(() => (other ? between(all!, centre!, other) : null), [all, centre, other]);
  /** A link shows the way between two that are not connected, or not any more. */
  const unlinked = !!other && !passage;
  /** What to run again. An open run lies over it. */
  const plan = (!column && !follow && !wantedRun && findPlan(plans, place.again)) || null;
  // the open run can also stand for all runs that led to what is in one table
  const past = useMemo(
    () => (all && isPast(wantedRun) ? readPast(all, runs, wantedRun!) : null),
    [all, runs, wantedRun],
  );
  const run = past?.run ?? single.run;
  const trace = past ?? single.trace;
  const [page, setPage] = useState<{ of: string; name: string } | null>(null);
  const [moment, setMoment] = useState<{ run: string; at: number | null }>({ run: '', at: null });
  const head = moment.run === run?.id ? moment.at : null;
  const roomy = size.width >= TABLET && high >= TALL;
  const nameOf = useCallback((node: string) => all?.tiles[all.byKey.get(node)!]?.name ?? node, [all]);
  const [planHigh, setPlanHigh] = useState(0);
  // a run that only tests has no tables of its own to put on a map
  const halved = place.as === 'both' && !run?.visits.size ? (table ? 'map' : 'time') : place.as;
  const as = !trace || !all ? 'map' : halved === 'both' && !roomy ? 'time' : halved;
  const [along, both] = [as !== 'map', as === 'both'];
  /** Changes that touch or reach something on the map. */
  const shown = useMemo(() => {
    const on = new Set(all?.tiles.flatMap((t) => t.changes?.map((c) => c.change.id) ?? []));
    return changes.filter((c) => on.has(c.id));
  }, [all, changes]);
  const asks = written.only.join('\n');
  const { rules, gone } = useMemo(
    () =>
      settle(
        written.only.flatMap((r) => fromText(r) ?? []),
        shown,
      ),
    [asks, shown],
  );
  const asking = new Set(rules.filter((r) => isState(r)).map((r) => r.value));
  /** Keeps the rules of the other kind: a state dims the rest of the map, all others take it away. */
  const setFilter = (states: Set<Picked>) =>
    go({ only: [...rules.filter((r) => !isState(r)).map(asText), ...[...states].map((s) => `status:${s}`)] });
  // what is followed, and a run along time, are asked for by name and stay whole
  const hiding = useMemo(
    () => (follow || column || along || plan ? NO_RULES : rules.filter((r) => !isState(r))),
    [rules, follow || !!column || along || !!plan],
  );
  const about = hiding.find((r) => r.field === 'change' && !r.not)?.value;
  /** The change that is on show. */
  const change = shown.find((c) => c.id === about) ?? null;
  // a line more says why the open run failed, or what is missing
  const more =
    run?.cause ||
    run?.past?.behind ||
    (column && number && doubt(number, nameOf)) ||
    (change && harms(change, nameOf).length > 0);
  const [wayHigh, waySized] = useHigh();
  const low = plan
    ? planHigh + 26
    : Math.max(
        (wide ? 92 : run && as === 'time' ? 84 : 132) + (more ? (wide ? 34 : 48) : 0),
        column ? wayHigh + 26 : 0,
      );
  /** What the run on the map worked on or left waiting. Who goes to a table outside of it sees that among all others. */
  const ran = useMemo(() => {
    if (!all || !run || !trace || along || follow || column) return null;
    const began = trace.causes.flatMap((c) => c.node ?? []);
    const own = new Set([...run.visits.keys(), ...trace.held, ...began].filter((key) => all.byKey.has(key)));
    // a filter or a table that the run never touched is looked for among all of them
    if (table && all.byKey.has(table) && !own.has(table)) return null;
    return all.tiles.some((t) => own.has(t.key) && passes(t, hiding)) ? own : null;
  }, [all, run, trace, along, follow, !!column, table, hiding]);
  /** The change has the lower edge, unless a run is there. */
  const barred = !!change && !run && !follow && !column && !place.runs;
  /** Where filters have no room beside the buttons they are in a row below them. */
  const row = hiding.length > (barred ? 1 : 0) && size.width < INLINE ? 50 : 0;
  const freeRoom = (screen: Screen) => {
    const room = mapRoom(screen);
    return { ...room, height: room.height - row };
  };
  /** The strip of the run is higher than what the map leaves free below it. */
  const aboveStrip = (screen: Screen) => {
    const room = freeRoom(screen);
    return {
      ...room,
      height: room.height - Math.max(0, low - lowest(screen)),
      tall: screen.height > screen.width,
    };
  };
  /** The tables that may be on the map. */
  const base = useMemo(() => {
    if (all && plan) return planView(all, plan);
    const some = all && narrow(ran ? runOnly(all, ran) : all, hiding);
    const left =
      some && asksForLocks(hiding)
        ? { ...some, tiles: some.tiles.map((t): Tile => ({ ...t, locked: t.guarded })) }
        : some;
    if (!left || !about) return left;
    const turned = left.tiles.map((t): Tile => {
      const own = t.changes?.find((c) => c.change.id === about);
      return { ...t, turned: own?.breaks || own?.touch ? own : undefined };
    });
    return withAdded(
      { ...left, tiles: turned },
      shown.find((c) => c.id === about)!,
    );
  }, [all, hiding, about, plan, ran]);
  const by = isGroup(place.by) ? place.by : 'domain';
  const sort = isSort(place.sort) ? place.sort : null;
  const shut = useMemo(() => new Set(place.fold?.split(',')), [place.fold]);
  /** What the change on show does to each table that is left. */
  const ofOne = base?.tiles.flatMap((t) => t.changes?.filter((c) => c.change === change) ?? []) ?? [];
  /** The lower edge of the map without a half below it. */
  const end = high - low + 6;
  const [halves, setHalves] = useState<{ map: Painter | null; time: Painter | null }>({
    map: null,
    time: null,
  });
  const [pointed, setPointed] = useState<string | null>(null);
  const way = column && `${column} ${number?.id ?? ''}`;
  const scope = [
    wanted,
    way ??
      (follow ? (passage ? `${centre} ${other}` : `${centre} ${before} ${after}`) : plan ? planId(plan) : ''),
    wide,
    ran ? run!.id : '',
    ...hiding.map(asText),
    by,
  ].join('|');
  const openedIn = along ? run!.id : scope;
  const { cells, turned } = opened.scope === openedIn ? opened : { cells: NONE, turned: null };
  const [wished, setShare] = useKept<number | null>('map share', null);
  /** The time of a run gets the height that the map of its tables can't fill. */
  const even = useMemo(() => {
    if (!both || wished) return EVEN;
    const room = partRoom({ width: size.width, height: high * EVEN });
    const view = runView(all!, run!.visits, { slots: rowsFor(room), opened: cells });
    const { all: part, zoom } = spread(layout(view, room), room);
    return EVEN - Math.max(0, room.height - part.height * zoom - AIR) / high;
  }, [both, wished, all, run, size, high, cells]);
  const share = shareIn(wished ?? even, end, high);

  const onMap = useMemo((): OnMap | null => {
    if (!run) return null;
    const slow = trace ? [...run.visits.values()].filter((v) => trace.slow.has(v.span)) : [];
    // dragged back to before it happened, nothing has failed yet
    const known = (c: Cause) => head === null || (trace!.byId.get(c.span)?.end ?? 0) <= head;
    const causes = run.status === 'failed' ? (trace?.causes ?? []).filter(known) : [];
    const origin = new Set(causes.flatMap((c) => c.node ?? []));
    return {
      run,
      head,
      origin,
      held: trace?.held ?? NOTHING,
      behind: trace?.behind ?? NONE_BEHIND,
      changes: trace?.changes,
      slow: new Set(slow.map((v) => v.node)),
    };
  }, [run, trace, head]);
  /** Without what only feeds them. */
  const own = useMemo(() => base?.tiles.filter((t) => !t.guest && !t.turned?.added) ?? [], [base]);
  const counted = useMemo(() => {
    if (!onMap) return own;
    const ran = own.map((t) => ({ ...t, ...markOf(onMap, t) }));
    return ran.filter((t) => !t.absent);
  }, [own, onMap]);
  // a state only dims the rest while its button is there to press again
  const pressed = (!follow || along) && !column ? PICKS.filter((s) => asking.has(s)) : [];
  const states = pressed.filter((s) => counted.some((t) => isIn(t, new Set([s])))).join();
  const filter = useMemo(() => new Set(states ? (states.split(',') as Picked[]) : []), [states]);
  const details = useMemo(() => {
    const on = new Set(readDetails(told));
    // who asks for tables with a mark, or for failures, wants to see those
    if (filter.has('look') || hiding.some((r) => r.field === 'known')) on.add('warnings');
    if (filter.has('failed') || filter.has('blocked')) on.add('waiting');
    return on;
  }, [told, filter, hiding]);
  const lanes = useMemo(() => {
    const some = base && regroup(base, by);
    return some && (ran || plan ? some : dress(some, details));
  }, [base, by, details, !!ran, !!plan]);

  /** The last runs of pipelines where those failed. */
  const red = useMemo(() => {
    const last = new Map([...runs].reverse().map((r) => [r.name, r]));
    return [...last.values()].filter((r) => r.status === 'failed');
  }, [runs]);
  const failing = all?.tiles.filter((t) => t.status === 'failed').length ?? 0;
  /** Pipelines that failed before any table did. Where only a part is shown, those that hold up some of it. */
  const stopped = useMemo(() => {
    if (failing || run) return [];
    const held = new Set(own.map((t) => t.problem?.id));
    const all = red.map((r) => ({ run: r, holds: !!r.cause?.problem && held.has(r.cause.problem) }));
    return all.filter(({ holds }) => holds || !hiding.length);
  }, [failing, run, red, own, hiding.length]);
  /** Failed pipelines that no count at the top is about. */
  const untold = useMemo(() => {
    if (follow) return red;
    const told = new Set(own.flatMap((t) => (t.status === 'failed' && t.problem?.id) || []));
    return red.filter((r) => !told.has(r.cause?.problem ?? '') && !stopped.some((s) => s.run === r));
  }, [follow, red, own, stopped]);
  const showStopped = () => {
    const [first, more] = stopped;
    const problem = problems.get(first.run.cause?.problem ?? '');
    if (more) go({ runs: true, table: null }, true);
    else if (problem) showHold(problem);
    else go({ run: first.run.id, table: null, as: 'both' }, true);
  };
  const title = [
    failing ? `${failing} failed` : red.length > 0 && `${plural(red.length, 'pipeline')} failed`,
    live?.shut ? 'Signed out' : live?.silent[0] && said(live.silent[0]),
    source?.name,
    'PipeOPS',
  ];
  // the tab says it too, from behind another one
  useEffect(() => void (document.title = title.filter(Boolean).join(' · ')), [title.join()]);
  /** Of every lane its largest group, and its largest with a table that says what went wrong. */
  const [largest, telling] = useMemo(() => {
    const groups = new Map<string, Tile[]>();
    for (const t of lanes?.tiles ?? []) {
      const group = `${t.domain}|${t.stage}`;
      groups.set(group, [...(groups.get(group) ?? []), t]);
    }
    const most = (counts: (group: Tile[]) => boolean) => {
      const sizes = new Map([...groups.values()].map(([t]) => [t.domain, 0]));
      for (const group of groups.values())
        if (counts(group)) sizes.set(group[0].domain, Math.max(sizes.get(group[0].domain)!, group.length));
      return [...sizes.values()];
    };
    return [most(() => true), most((group) => group.some(speaks))];
  }, [lanes]);
  const fitting =
    follow ||
    column ||
    ((hiding.length || plan || ran || by !== 'domain') && lanes && isPlain(lanes, by !== 'domain'))
      ? SLOTS[wide ? 'wide' : 'phone']
      : !wide
        ? pageSlots(
            { width: mapRoom(size).width, height: size.height - 122 - row - lowest(size) },
            new Set(lanes?.tiles.map((t) => t.stage)).size,
          )
        : slotsFor(largest, ran ? aboveStrip(size) : freeRoom(size), telling);
  /** What someone looks at stays as it is when there is news: its order, and how much of it is folded away. */
  const looking = `${scope}|${sort}|${states}|${size.width}x${size.height}`;
  const drawn = useRef({ of: '', order: undefined as View['order'], slots: 0 }).current;
  const slots = live && drawn.of === looking ? drawn.slots : fitting;
  const build = useMemo(() => {
    if (!all) return null;
    const kept = live && drawn.of === looking ? drawn.order : undefined;
    return (pinned: string[]) => {
      const room: Room = { slots, opened: cells, first: filter, before: kept, pinned };
      if (column)
        return number ? valuePath(all, number, columns, room) : columnPath(all, columns!, column, room);
      const bare = dress(all, details);
      if (passage) return stepByStep(bare, passage, [centre!, other!], room);
      if (follow) return followView(bare, centre!, before, after, room);
      const arranged = { ...room, double: !wide, order: sort ? ORDERS[sort] : undefined, shut };
      // someone who chose several domains tells them apart, however few tables those have
      const several = hiding.filter((r) => r.field === 'domain').length > 1;
      return platformView(lanes!, arranged, by !== 'domain' || several);
    };
  }, [all, lanes, hiding, sort, scope, cells, filter, slots, wide, columns, number, shut, passage, details]);
  const plain = useMemo(() => build && build([]), [build]);
  // a table found by name, or where a failure began, may be folded away, and then takes the last place in its group
  const away = (key: string) => !!plain && !plain.byKey.has(key) && base!.byKey.has(key);
  const lost = column ? null : ([table, ...(onMap?.origin ?? [])].find((key) => key && away(key)) ?? null);
  const map = useMemo(() => (lost ? build!([lost]) : plain), [build, plain, lost]);
  useEffect(() => void (map && Object.assign(drawn, { of: looking, order: map.order, slots })), [map]);
  const [wideCard, setCardWide] = useKept('card', CARD.usual);
  const widest = Math.max(CARD.usual, Math.min(CARD.most, size.width - MAP));
  const cardWide = Math.min(wideCard, widest);
  /** A run along time ends where the card begins. */
  const taken = table && wide ? cardWide + 6 : 0;
  const line = useMemo(() => {
    if (!along) return null;
    const free = { ...size, width: size.width - taken - safeLeft - safeRight };
    const room = both
      ? timeRoom(free, high * (1 - share), BELOW, low)
      : timeRoom(free, high, HEAD.usual, low);
    const began = trace!.causes.flatMap((c) => c.node ?? []);
    const build = (pinned: string[]) => timeline(trace!, all!, room, cells, [...began, ...pinned]);
    return { build, plain: build([]) };
  }, [along, both, both && share, trace, all, size, low, cells, taken, safeLeft, safeRight]);
  const folded = table && line?.plain.view.tiles.some((t) => t.more?.keys.includes(table)) ? table : null;
  const timed = useMemo(
    () => (line && folded ? line.build([folded]) : (line?.plain ?? null)),
    [line, folded],
  );
  const pinned = both && table && !timed!.view.byKey.has(table) ? table : null;
  const part = useMemo(() => {
    if (!both) return null;
    const { origin } = onMap!;
    const whole = { ...onMap!, head: null };
    const tiles = all!.tiles.map((t) => ({ ...t, status: markOf(whole, t).status }));
    const slots = rowsFor(partRoom({ width: size.width, height: high * share }));
    const ahead = new Set(timed!.view.tiles.map((t) => t.key));
    const ran = new Map([...run!.visits.keys(), ...origin].map((key) => [key, true]));
    return runView({ ...all!, tiles }, ran, {
      slots,
      opened: cells,
      first: filter,
      pinned: pinned ? [pinned] : [],
      ahead,
    });
  }, [timed, both, run, cells, filter, pinned]);
  const view = part ?? timed?.view ?? map;
  const stageOf = useCallback((node: string) => all?.tiles[all.byKey.get(node)!]?.stage, [all]);

  /** With the tables that the change on show would add, so that the path of a table goes on into them. */
  const whole = useMemo(() => (all && change ? withAdded(all, change) : all), [all, change]);
  const its = page?.of === table ? page!.name : null;
  const chosen = { all: whole, table, centre, page: its, filter, counted };
  const main = useChosen(view, chosen);
  const below = useChosen(both ? timed!.view : null, chosen);
  const picked = main.picked ?? below.picked;
  const card = main.card ?? below.card;
  /** Tables between the followed one and the one whose card is open. */
  const apart = useMemo(
    () =>
      centre && card && card.key !== other && !timed ? (between(all!, centre, card.key)?.size ?? 0) - 2 : 0,
    [all, centre, other, card?.key, timed],
  );
  const steps = useMemo(() => {
    const sizes = (way: 'in' | 'out') => {
      const found: number[] = [];
      for (const depth of reach(all!, all!.byKey.get(centre!)!, way).values())
        if (depth) found[depth - 1] = (found[depth - 1] ?? 0) + 1;
      return found;
    };
    return follow ? { before: sizes('in'), after: sizes('out') } : null;
  }, [all, centre]);

  /** Shows more of some cells, or folds them again once nothing is left to show. */
  const turn = (names: string[], fold: boolean, turned = names[0]) => {
    const next = new Map(cells);
    for (const name of names)
      if (fold) next.delete(name);
      else next.set(name, (next.get(name) ?? 0) + 1);
    setOpened({ scope: openedIn, cells: next, turned });
  };
  /** Folds a layer away, or shows it again as it was. */
  const foldStage = (stage: Stage) => {
    const next = new Map([...cells].filter(([cell]) => !cell.endsWith(`|${stage}`)));
    setOpened({ scope: openedIn, cells: next, turned: stage });
    const after = STAGES.filter((s) => shut.has(s) !== (s === stage));
    go({ fold: after.join() || null });
  };
  const turnStage = (column: number) => {
    if (shut.has(STAGES[column]) && !part) return foldStage(STAGES[column]);
    const folded = (part ?? view!).tiles.filter((t) => t.more && t.column === column);
    const left = folded.filter((t) => t.more!.keys.length);
    turn(
      (left.length ? left : folded).map((t) => t.cell),
      !left.length,
      STAGES[column],
    );
  };
  /** Whoever asks for a table that is left out wants to see it. */
  const allow = (key: string) => !base!.byKey.has(key) && (plan ? { again: null } : { only: [] });
  /** Selects a table, and goes there when it is outside the steps on show. */
  const select = (key: string) => ({
    table: key,
    ...(follow && !map!.byKey.has(key) && { follow: key }),
    ...allow(key),
  });
  /** To the table where a failure began, or to the step that failed when it is not about a table. */
  const showCause = ({ node, span }: Cause) => {
    setWhy(run!.id);
    if (node && all!.byKey.has(node)) {
      const there = as === 'both' || (as === 'time' && timed!.view.byKey.has(node));
      return go({ ...select(node), as: there ? as : roomy ? 'both' : 'map' }, true);
    }
    let step = trace!.byId.get(span);
    while (step?.parent && step.parent !== trace!.root) step = step.parent;
    if (step) go({ table: `step#${step.id}`, as: as === 'both' ? as : 'time' }, true);
  };
  /** The run that someone opened to know why it failed. */
  const [why, setWhy] = useState<string | null>(null);
  // what holds something up is found once its run is there
  const [sought, setSought] = useState<Problem | LateFile | null>(null);
  /** The days of a pipeline among all others. */
  const showGap = ({ pipeline, due }: Gap) => {
    left.set(wanted!, { open: new Map([[pipeline, due.length]]), scroll: 0, at: pipeline });
    go({ runs: true, table: null }, true);
  };
  const showAsked = (asked: Asked) => {
    add(asked);
    go({ value: asked.id, column: null, table: null }, true);
  };
  const showPlan = (plan: Plan) => {
    const rest = { run: null, follow: null, column: null, value: null, table: null };
    go({ again: planId(plan), ...rest, only: [] }, true);
  };
  const showHold = (hold: Problem | LateFile) => {
    if (!runs.some((r) => r.id === hold.trace)) return;
    const table = 'began' in hold ? (hold.began.find((node) => all!.byKey.has(node)) ?? null) : null;
    if (!table) setSought(hold);
    setWhy(hold.trace!);
    const as = roomy ? 'both' : table ? 'map' : 'time';
    go({ run: hold.trace!, as, table, follow: null, only: [] }, true);
  };
  useEffect(() => {
    if (!sought || !timed || trace?.run.id !== sought.trace) return;
    setSought(null);
    // a task of many steps has no bar of its own, and then the run as a whole shows it best
    for (let s = trace!.byId.get(sought.span!); s && s.parent; s = s.parent) {
      const key = [`step#${s.id}`, ...s.writes].find((k) => timed.view.byKey.has(k));
      if (key) return go({ table: key });
    }
  }, [sought, timed, trace]);
  /** A step that writes no table is not on the map. */
  const showAs = (as: As) =>
    go({ as, table: as === 'map' && card && !all!.byKey.has(card.key) ? null : table });
  const pick = (key: string | null) => !isAdded(key) && go({ table: key });
  const open = (t: Tile) => {
    if (t.turned?.added) return;
    if (t.more) {
      turn([t.cell], !t.more.keys.length);
      if (t.key === table) go({ table: t.more.keys[0] ?? null });
    } else if (t.part?.unknown || t.part?.column === '*') pick(t.key);
    else if (t.part) go({ column: t.key, value: null, table: null }, true);
    else if (timed || column) pick(t.key);
    else if (t.key !== centre) go({ table: t.key, follow: t.key, before: 2, after: 2 }, true);
  };
  /** Only what lies between the table that is followed and another one. */
  const showWay = (to: string) => go({ to, table: null, as: 'map' }, true);
  const find = (key: string) => {
    setFinding(false);
    if (centre && between(all!, centre, key)) return showWay(key);
    go({ table: key, follow: follow ? key : null, column: null, value: null, ...allow(key) }, true);
  };
  const show = (next: Rule[], deeper = false) => {
    setFinding(false);
    go(
      {
        only: next.map(asText),
        table: null,
        again: null,
        ...((follow || column) && { follow: null, column: null, value: null }),
      },
      deeper,
    );
  };
  /** Open pull requests, the one that breaks something in front. */
  const waiting = shown
    .filter((c) => c.state === 'open')
    .sort((a, b) => Number(!!b.breaks) - Number(!!a.breaks));
  const ofChange = (id: string | null): Rule[] => (id ? [{ field: 'change', value: id }] : []);
  const showChange = (id: string | null) =>
    show([...rules.filter((r) => r.field !== 'change'), ...ofChange(id)]);
  /** From anywhere to all that one change touches. */
  const openChange = (id: string) =>
    go(
      {
        ...{ only: ofChange(id).map(asText), table: null, follow: null },
        ...{ run: null, as: 'map', column: null, value: null, again: null, runs: false },
      },
      true,
    );
  const blame = (ids: string[] = NO_IDS) => (
    <Before changes={ids.flatMap((id) => shown.find((c) => c.id === id) ?? [])} onChange={openChange} />
  );

  /** The last step that arrow keys took along the flow. */
  const came = useRef<Came | null>(null);
  const keyboard = useFocus();
  // before the picture is on screen, or the first key after it gets lost
  useLayoutEffect(() => {
    const press = (e: KeyboardEvent) => {
      const at = e.target as HTMLElement;
      if (!view || finding || within || at.closest('input, select')) return;
      const onMap = at === document.body || !!at.closest('.stage');
      if (e.key === '/') {
        e.preventDefault();
        setFinding(true);
      } else if (e.key === 'Escape') {
        // one thing less each time, and never back into something that was closed
        if (keyboard() && at.closest('.card')) document.querySelector<HTMLElement>('.stage')!.focus();
        else if (place.runs) go({ runs: false });
        else if (picked) pick(null);
        else if (other && !timed) go({ to: null });
        else if (follow && !timed) go({ follow: null });
        else if (run) go({ run: null, as: 'map' });
        else if (column) go({ column: null, value: null });
        else if (plan) go({ again: null });
        else go({ only: [] });
      } else if (e.key === 'Tab' && !e.shiftKey && card && at.closest('.stage')) {
        // the names of all domains and layers lie between the map and its card
        e.preventDefault();
        document.querySelector<HTMLElement>('.card')!.focus();
      } else if (e.key === 'Enter' && onMap && picked) open(picked);
      else if (e.key.startsWith('Arrow') && onMap) {
        e.preventDefault();
        const time = timed && (!both || at.closest('.below')) ? timed : null;
        const from = (time && both ? below : main).picked?.index ?? null;
        if (time) {
          const next = walkAlong(time, from, e.key);
          return next === null ? undefined : pick(time.view.tiles[next].key);
        }
        const next = walk(view, from, e.key, tall, came.current);
        if (!next) return;
        came.current = next.came;
        pick(next.to.key);
      }
    };
    addEventListener('keydown', press);
    return () => removeEventListener('keydown', press);
  });

  // on a phone a card lies over the map, and the map makes room for as much as it covers
  const [cardHigh, cardSized] = useHigh();
  /** It can open over the table that was pressed. The second of two presses still goes to that table. */
  const cardOpens = useCallback(
    (el: HTMLElement) => {
      const forget = cardSized(el);
      el.style.pointerEvents = 'none';
      const timer = setTimeout(() => (el.style.pointerEvents = ''), TWICE);
      return () => {
        forget();
        clearTimeout(timer);
      };
    },
    [cardSized],
  );
  const [holdsHigh, holdsSized] = useHigh();
  /** Asked who gets to personal data, or past a label, and nothing else lies over the map. */
  const guarding = hiding.find((r) => r.field === 'known' && !r.not && [PERSONAL, OPEN].includes(r.value));
  const loose = guarding?.value === OPEN;
  const crowded = !!guarding && !!access && !card && !run && !barred && !place.runs;
  const crowd = useMemo(() => (crowded ? crowdOf(own, loose) : null), [crowded, own, loose]);
  const aside = !!card || !!crowd;
  const asideLeast = crowd ? Math.min(widest, widthFor(crowd.people.length)) : 0;
  const asideWide = Math.max(cardWide, asideLeast);
  const covered = aside && !wide ? cardHigh + 16 : 0;
  const [deep, setDeep] = useState(false);
  /** On a low screen the card of what is followed folds to its name, so that the way to and from it can be seen. */
  const hangs = flat && !along && !!card && card.key === centre;
  const pull = usePull(deep, setDeep, hangs, () =>
    card ? pick(null) : show(rules.filter((r) => r !== guarding)),
  );
  /** On a small screen a card takes the place of what lies over the lower edge. */
  const roomForBars = !aside || (wide && !flat);
  const beside = (aside && wide ? asideWide + 30 : 24) + safeRight;
  const holds = useMemo(
    () =>
      holdsOf(
        counted.filter((t) => isIn(t, filter)),
        counted,
      ),
    [counted, filter],
  );
  const held = !run && !column && !barred && !plan && !aside && !place.runs && holds.length > 0;
  const above = held ? holdsHigh : 0;
  const inset = useMemo(() => {
    const lanes = view?.kind === 'lanes';
    const bars = (run || column || barred || plan) && !(flat && aside);
    const bottom = bars ? low : lowest(size) + (above && above + (topped ? 10 : 0));
    if (both) return { top, right: beside, bottom: 16, left: 24 + safeLeft };
    if (timed)
      return {
        top: HEAD.usual,
        right: wide ? beside : 8,
        bottom: covered || bottom,
        left: wide ? 24 + safeLeft : 8,
      };
    if (!wide)
      return {
        top: (follow || column ? 100 : lanes ? 122 : 88) + row,
        right: 6,
        bottom: covered || (above && !topped ? 92 + above : bottom),
        left: 6,
      };
    const folded = hangs && !deep;
    return {
      top: folded ? cardHigh + 76 : (follow ? 76 : lanes && tall ? 136 : top) + row,
      right: folded ? 24 + safeRight : beside,
      bottom,
      // beside a card the names of domains lie over the map
      left: (!lanes || tall || aside ? 24 : 134) + safeLeft,
    };
  }, [
    wide,
    tall,
    follow,
    beside,
    covered,
    view?.kind,
    !!run,
    both,
    low,
    row,
    barred,
    !!plan,
    above,
    flat,
    topped,
    safeLeft,
    aside,
    hangs && !deep && cardHigh,
  ]);
  const insetBelow = useMemo(
    () => ({
      top: BELOW,
      right: wide ? beside : 8,
      bottom: covered || low,
      left: wide ? 24 + safeLeft : 8,
    }),
    [wide, beside, covered, low, safeLeft],
  );

  const Failed = STATUS_ICON.failed;
  // where domains are pages, it also turns them into numbers
  const fit = !place.runs && (!wide || mapLoose || timeLoose) && (
    <Hint tip={<b>Fit everything</b>}>
      <button className="pill square" aria-label="Fit everything" onClick={() => setFitted((n) => n + 1)}>
        <Maximize size={18} />
      </button>
    </Hint>
  );
  const arranged = !follow && !along && !column;
  const views = veiled && !place.runs && (
    <Views
      key={`${wanted} for ${loaded!.file.audience}`}
      shelf={`${wanted} for ${loaded!.file.audience}`}
      name={nameFor(place, all!, run?.name) || (source?.name ?? '')}
      place={veiled.hide({ ...place, graph: wanted!, show: told })}
      tells={tells(place, all!)}
      fits={(kept) => !isLost(veiled.find(kept), all!)}
      onOpen={(kept) => go(kept, true)}
      reader={source}
      changed={!!told || (arranged && (!!sort || by !== 'domain'))}
    >
      {!along && !column && !run && !plan && (
        <Tell
          details={detailsFor(follow ? view! : base!)}
          on={readDetails(told)}
          onDetails={(on) => {
            const next = writeDetails(on);
            setUsual(next);
            go({ show: next || null });
          }}
        />
      )}
      {arranged && (
        <Arrange
          {...{ all: all!, rules, by, sort, groups: groupsFor(all!, by), sorts: sortsFor(all!, sort) }}
          onRules={(next) => show(next)}
          onBy={(next) => go({ by: next === 'domain' ? null : next, table: null })}
          onSort={(next) => go({ sort: next })}
        />
      )}
    </Views>
  );
  const settings = (
    <Settings
      size={sized}
      reader={source}
      onSize={(next) => {
        resize(next);
        setSize(windowSize());
      }}
    />
  );
  /** Nothing else is open, and there are other places to go. */
  const leaves = !run && !column && !barred && !plan && !place.runs;
  const places = (
    <>
      {sources.length > 1 && (
        <Hint
          tip={all ? `${plural(all.tiles.length, 'table')}. Press to open another platform` : ''}
          side={topped ? 'bottom' : 'top'}
        >
          <span className="pick">
            <select
              className="pill"
              aria-label="Platform"
              value={wanted}
              onChange={(e) => {
                const graph = e.target.value;
                const rest = { table: null, follow: null, again: null };
                go({ graph, ...rest, runs: false, only: [], fold: null }, true);
              }}
            >
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
            <ChevronsUpDown size={16} />
          </span>
        </Hint>
      )}
      {runs.length > 0 && (
        <Hint
          tip={
            <>
              <b>{plural(runs.length, 'run')}</b>
              {red.length > 0 && <span>{plural(red.length, 'pipeline')} failed at the last run</span>}
              {red.slice(0, NAMED).map(({ id, name, cause }) => (
                <Fragment key={id}>
                  <span className="state failed">
                    <Failed size={14} />
                    {name}
                  </span>
                  <Reason cause={cause} problem={problems.get(cause?.problem ?? '')} />
                </Fragment>
              ))}
              {red.length > NAMED && <span>and {red.length - NAMED} more pipelines failed</span>}
            </>
          }
          side={topped ? 'bottom' : 'top'}
        >
          <button className="pill" onClick={() => go({ runs: true, table: null }, true)}>
            <ChartGantt size={18} />
            Runs
            {untold.length > 0 && (
              <span
                className={
                  untold.some((r) => isNew(problems.get(r.cause?.problem ?? ''))) ? 'red new' : 'red'
                }
              >
                <Failed size={16} role="img" aria-label="with failures" />
              </span>
            )}
          </button>
        </Hint>
      )}
    </>
  );
  if (problem && sources.length && !source)
    return (
      <div className="notice">
        <p>There is no platform “{wanted}” here</p>
        <button className="pill" onClick={() => location.assign(location.pathname)}>
          Open {sources[0].name}
        </button>
      </div>
    );
  if (problem) return <p className="notice">{problem}</p>;
  return (
    <main>
      {view && !view.tiles.length ? (
        <p className="notice">No table matches</p>
      ) : view ? (
        <>
          <div
            className="half"
            inert={place.runs}
            style={{ top: 0, bottom: both ? `${(1 - share) * 100}%` : 0 }}
          >
            <LineageCanvas
              key={loaded!.id}
              name={loaded!.id}
              {...{ view, all: along || !lanes ? all! : lanes, news: all!, by, turned, inset, fitted }}
              {...{ lit: main.lit, hits: main.hits, selected: main.picked?.index ?? null }}
              scope={both ? `${run!.id} alone` : scope}
              time={both ? null : (timed?.picture ?? null)}
              run={onMap}
              room={both ? partRoom : ran ? aboveStrip : freeRoom}
              paged={!wide && !both}
              onLoose={setMapLoose}
              onPainter={(map) => setHalves((h) => ({ ...h, map }))}
              onDomain={(d) => {
                const [value] = valuesOf(
                  lanes!.tiles.find((t) => t.domain === d)!,
                  by as Field,
                );
                const rule: Rule = value
                  ? { field: by as Field, value }
                  : { field: 'known', value: 'no owner' };
                show([...rules.filter((r) => r.field !== rule.field || r.not), rule], true);
              }}
              onStage={turnStage}
              onFold={foldStage}
              onPick={(i) => pick(i === null ? null : view.tiles[i].key)}
              onOpen={(i) => open(view.tiles[i])}
              {...(both && { pointed, onPoint: setPointed })}
            />
          </div>
          {both && (
            <>
              <div className="half below" style={{ top: `${share * 100}%`, bottom: 0 }}>
                <LineageCanvas
                  view={timed!.view}
                  {...{ all: all!, news: all!, turned, fitted, pointed }}
                  {...{ lit: below.lit, hits: below.hits, selected: below.picked?.index ?? null }}
                  scope={run!.id}
                  name={loaded!.id}
                  time={timed!.picture}
                  run={onMap}
                  inset={insetBelow}
                  onLoose={setTimeLoose}
                  onPainter={(time) => setHalves((h) => ({ ...h, time }))}
                  onDomain={() => {}}
                  onStage={() => {}}
                  onPoint={setPointed}
                  onPick={(i) => pick(i === null ? null : timed!.view.tiles[i].key)}
                  onOpen={(i) => open(timed!.view.tiles[i])}
                />
              </div>
              <Tie {...halves} table={pointed ?? card?.key ?? null} />
            </>
          )}
          {trace && roomy && !follow && (
            <Divider
              {...{ as, share }}
              end={end}
              right={card && wide ? cardWide + 24 + safeRight : 0}
              onShare={(way, share) => {
                setShare(share);
                if (way !== as) showAs(way);
              }}
            />
          )}
        </>
      ) : (
        <p className="notice">Drawing the platform…</p>
      )}
      <p className="unseen" aria-live="polite">
        {picked &&
          aloud(
            picked,
            card && { near: main.card && besides(view!, main.card, came.current), onMap, trace, problems },
          )}
      </p>
      {loaded && place.runs && runs.length > 0 && (
        <Runs
          {...{ runs, problems, stageOf }}
          gaps={gaps.pipelines}
          key={loaded.id}
          kept={left.get(wanted!) ?? left.set(wanted!, { scroll: 0 }).get(wanted!)!}
          slots={
            wide ? Math.max(3, Math.min(8, Math.floor((size.width - safeLeft - safeRight - 238) / 124))) : 3
          }
          narrow={!wide}
          onRun={(id) => go({ runs: false, run: id, as: 'both' }, true)}
        />
      )}
      {all &&
        (gone ||
          unlinked ||
          isLost(place, all) ||
          (written.dag && !runOf(runs, written.dag, written.dagRun)) ||
          (place.again && !findPlan(plans, place.again))) && (
          <p className="lost" role="status">
            {unlinked
              ? 'Nothing leads from one of these two tables to the other'
              : 'This link points at something that is not on this map'}
            <button
              aria-label="Close this message"
              onClick={() =>
                go({
                  ...{
                    table: null,
                    follow: unlinked ? centre : null,
                    column: null,
                    value: null,
                    again: null,
                  },
                  only: rules.map(asText),
                })
              }
            >
              <X size={18} />
            </button>
          </p>
        )}
      <div className={row ? 'top two' : 'top'}>
        {(follow || place.runs || column || plan || run || barred) && (
          <Hint tip="Back to where you came from (Esc)">
            <button className="pill back" onClick={back} aria-label="Back">
              <ArrowLeft size={18} />
              <span className={follow || run || barred ? 'wide-only' : ''}>Back</span>
            </button>
          </Hint>
        )}
        {passage && !timed && (
          <Between
            {...{ all: all!, passage }}
            ends={[centre!, other!]}
            onEnd={() => setFinding(true)}
            onClose={() => go({ to: null }, true)}
          />
        )}
        {steps && !passage && !timed && (
          <>
            {steps.before.length > 0 && (
              <Steps label="before" value={before} sizes={steps.before} onChange={(n) => go({ before: n })} />
            )}
            {steps.after.length > 0 && (
              <Steps label="after" value={after} sizes={steps.after} onChange={(n) => go({ after: n })} />
            )}
          </>
        )}
        {(!follow || timed) && !place.runs && !column && all && (
          <Health
            tiles={counted}
            stopped={stopped}
            problems={problems}
            onStopped={showStopped}
            chosen={filter}
            listed={held}
            calm={!run}
            isNew={isNew}
            onChange={setFilter}
            at={table}
            onGo={(key) => go(select(key))}
          />
        )}
        {hiding.length > (barred ? 1 : 0) && all && !place.runs && (
          <Rules
            rules={barred ? hiding.filter((r) => r.value !== change!.id) : hiding}
            all={all}
            count={own.length}
            of={all.tiles.length}
            took={builtTogether(own)}
            onRules={(next) =>
              show([...next, ...(barred ? ofChange(change!.id) : []), ...rules.filter(isState)])
            }
          />
        )}
        <span className="gap" />
        {topped && leaves && !follow && (
          <>
            {places}
            <span className="gap" />
          </>
        )}
        {/* the first on this side, as it comes and goes and must not move the others */}
        {topped && fit}
        {live && <Following {...{ live, last }} />}
        {waiting.length > 0 && !run && !follow && !column && !place.runs && (
          <Waiting
            open={waiting}
            shown={change?.state === 'open'}
            onShow={(id) => show([...hiding.filter((r) => r.field !== 'change'), ...ofChange(id)], !!id)}
          />
        )}
        {topped && views}
        <Hint
          tip={
            centre
              ? `Find a table, and see what is between it and ${nameOf(centre)} (/)`
              : 'Find a table by name, domain, layer or state (/)'
          }
        >
          <button
            className="pill square"
            aria-label="Find a table"
            ref={finder}
            onClick={() => setFinding(true)}
          >
            <Search size={19} />
          </button>
        </Hint>
        {topped && settings}
      </div>
      {card && all && (
        <aside
          className={deep ? 'card deep' : card.key === centre ? 'card followed' : 'card'}
          aria-label="Selected"
          tabIndex={-1}
          key={card.key}
          ref={cardOpens}
          style={
            wide
              ? ({
                  width: cardWide,
                  '--low': `${!flat && (run || column || barred || plan) ? low : lowest(size)}px`,
                } as React.CSSProperties)
              : undefined
          }
          {...((!wide || hangs) && pull)}
        >
          {(!wide || hangs) && <Pull open={deep} hangs={hangs} onOpen={setDeep} />}
          {card.part ? (
            <PartCard
              tile={card}
              nameOf={nameOf}
              open={!number && card.key === column}
              onColumn={() => go({ column: card.key, value: null, table: null }, true)}
              onTable={() => go({ column: null, value: null, table: card.part!.table }, true)}
              onRun={
                runs.length
                  ? (id) =>
                      go({ column: null, value: null, run: id, as: 'both', table: card.part!.table }, true)
                  : null
              }
              onClose={() => pick(null)}
            />
          ) : !all.byKey.has(card.key) ? (
            <StepCard
              {...{ trace: trace!, runs }}
              why={why === run?.id}
              id={card.key.split('#')[1]}
              onRun={(id) => go({ run: id, table: null }, true)}
              onClose={() => pick(null)}
            />
          ) : (
            <TableCard
              {...{ runs, run, trace, problems }}
              drawn={!!timed}
              why={why === run?.id}
              room={(wide ? cardWide : Math.min(size.width - 16, 600)) - 32}
              onRun={(id) => go({ run: id === run?.id ? null : id }, !run)}
              onPast={() => go({ run: pastId(card.key), as: roomy ? 'both' : 'time', table: null }, true)}
              tile={all.tiles[all.byKey.get(card.key)!]}
              part={page?.of === card.key ? page.name : null}
              onPart={(name) => setPage(name ? { of: card.key, name } : null)}
              nameOf={nameOf}
              all={all}
              following={card.key === centre}
              between={apart > 0 && { count: apart, name: nameOf(centre!), onWay: () => showWay(card.key) }}
              onFollow={() => {
                // on a phone what is followed would lie behind a card that is pulled up
                setDeep(false);
                if (timed || column)
                  go({ table: card.key, follow: card.key, as: 'map', column: null, value: null }, true);
                else open(card);
              }}
              asked={asked.filter((a) => a.table === card.key || a.through === card.key)}
              onColumn={
                source?.columns && !all.tiles[all.byKey.get(card.key)!].node!.columns_unknown
                  ? (name) => go({ column: keyOf(card.key, name), value: null, table: null }, true)
                  : null
              }
              onNumber={(id) => go({ value: id, column: null, table: null }, true)}
              onAsk={ask && (() => setWithin({ table: card.key }))}
              ask={ask}
              onAsked={showAsked}
              onReader={(who) => show([{ field: 'reader', value: who }])}
              onHold={showHold}
              onGap={showGap}
              onChange={openChange}
              blame={blame}
              plan={
                planFor(
                  plans,
                  all.tiles[all.byKey.get(card.key)!],
                  trace?.causes.find((c) => c.node === card.key)?.problem,
                ) ?? null
              }
              onPlan={showPlan}
              onShowRun={run && !roomForBars ? () => pick(null) : null}
              onStep={(key) => go(select(key))}
              onClose={() => pick(null)}
            />
          )}
        </aside>
      )}
      {crowd && (
        <aside
          className={deep ? 'card deep' : 'card'}
          aria-label="Who reads it"
          key={guarding!.value}
          ref={cardOpens}
          style={
            wide ? ({ width: asideWide, '--low': `${lowest(size)}px` } as React.CSSProperties) : undefined
          }
          {...(!wide && pull)}
        >
          {!wide && <Pull open={deep} hangs={false} onOpen={setDeep} />}
          <Crowd
            access={access!}
            {...{ room: (wide ? asideWide : Math.min(size.width - 16, 600)) - 32 }}
            crowd={crowd}
            loose={loose}
            onTable={(key) => go({ table: key })}
            onReader={(who) => show([{ field: 'reader', value: who }], true)}
            onClose={() => show(rules.filter((r) => r !== guarding))}
          />
        </aside>
      )}
      {aside && all && wide && !hangs && (
        <Grip
          name="Width of the card"
          tip={card ? 'Drag wider to see what is before and after it' : 'Drag wider for more people'}
          axis="x"
          className="edge"
          at={asideWide}
          range={[crowd ? asideLeast : CARD.least, widest]}
          scale={() => -1}
          style={{ right: asideWide + safeRight, height: cardHigh }}
          onTo={setCardWide}
          onReset={() => setCardWide(CARD.usual)}
        />
      )}
      {run && roomForBars && (
        <Strip
          {...{ run, problems, as, tall: roomy, head, stageOf }}
          causes={trace?.causes ?? []}
          table={card?.key ?? null}
          usual={trace?.usual}
          spent={trace?.spent ?? []}
          onCause={showCause}
          blame={blame}
          onTable={(key) => go(select(key))}
          others={run.past ? versions(all!, runs, run.past.node) : runs.filter((r) => r.name === run.name)}
          onHead={(at) => setMoment({ run: run.id, at })}
          onRun={(id) => go({ run: id })}
          onAs={showAs}
        />
      )}
      {column && roomForBars && (
        <Way
          sized={waySized}
          column={partOf(column)[1]}
          table={nameOf(partOf(column)[0])}
          about={reachOf(view!.tiles)}
          {...{ number, nameOf }}
          others={asked
            .filter((a) => keyOf(a.table, a.column) === column)
            .sort((a, b) => whichOf(a).localeCompare(whichOf(b), 'en', { numeric: true }))}
          onColumn={() => go({ value: null, column, table: null }, true)}
          onNumber={(id) => go({ value: id, column: null, table: null }, !number)}
          onAsk={ask && (() => setWithin({ table: partOf(column)[0], column: partOf(column)[1] }))}
          onDoubt={(t, c) => pick(keyOf(t, c))}
          onCompare={
            ask &&
            ((id, week) =>
              ask.compare(id, week).then((asked) => {
                add(asked);
                setAlone(null);
              }))
          }
          onAlone={() => setAlone(number?.id ?? null)}
          onTable={(t) => {
            const there = view!.tiles.find((tile) => tile.part?.table === t);
            if (there) pick(there.key);
          }}
        />
      )}
      {barred && roomForBars && (
        <Bar
          {...{ change: change!, nameOf }}
          first={runs.find((r) => r.id === change!.first_run?.trace)}
          onRun={(id) => go({ run: id, only: [], as: 'map' }, true)}
          others={shown.filter((c) => c.state === change!.state)}
          touched={ofOne.filter((c) => c.touch).length}
          reached={ofOne.filter((c) => !c.touch && !c.read).length}
          ends={base!.tiles.filter(
            (t) => t.stage === 'output' && t.changes?.some((c) => c.change === change && !c.read),
          )}
          onChange={showChange}
          onTable={(key) => go(select(key))}
        />
      )}
      {plan && roomForBars && !place.runs && (
        <Again
          key={planId(plan)}
          {...{ plan, problems, runs, nameOf }}
          most={wide ? 5 : 4}
          onHigh={setPlanHigh}
          onProblem={showHold}
        />
      )}
      {held && (
        <Holds
          whom={(tiles) => whomOf(all!, tiles)}
          {...{ holds, sized: holdsSized, isNew, plans, blame }}
          onPlan={showPlan}
          onHold={showHold}
        />
      )}
      {leaves && !topped && roomForBars && (
        <div className="dock">
          {places}
          {views}
          {fit}
          {settings}
        </div>
      )}
      {all && (
        <Finder
          open={finding || !!within}
          from={finder}
          to={keyboard}
          onOpenChange={() => {
            setFinding(false);
            setWithin(null);
          }}
          {...{ all, rules, ask, within, centre }}
          cut={loaded!.file.audience !== 'secret'}
          onNumber={(asked) => {
            setFinding(false);
            setWithin(null);
            showAsked(asked);
          }}
          onRules={show}
          onFind={find}
          onMetric={(key, name) => {
            find(key);
            setPage({ of: key, name });
            // what it is stands further down than a phone shows at first
            setDeep(true);
          }}
          onColumn={
            source?.columns
              ? (t, c) => {
                  setFinding(false);
                  go({ column: keyOf(t, c), value: null, table: null }, true);
                }
              : null
          }
        />
      )}
    </main>
  );
}

/** How high something is, for what has to stay clear of it. */
function useHigh(): [number, (el: HTMLElement) => () => void] {
  const [high, setHigh] = useState(0);
  const sized = useCallback((el: HTMLElement) => {
    const seen = new ResizeObserver(() => setHigh(el.offsetHeight));
    seen.observe(el);
    return () => seen.disconnect();
  }, []);
  return [high, sized];
}

/** What someone chose, as it looks in one picture. */
function useChosen(
  view: View | null | undefined,
  { all, table, centre, page, filter, counted }: Chosen,
): { picked: Tile | null; card: Tile | null; lit: Set<number> | null; hits: Set<number> | null } {
  const index = table ? view?.byKey.get(table) : undefined;
  const picked = index === undefined ? null : view!.tiles[index];
  const card = picked && !picked.more ? picked : null;
  const time = view?.kind === 'time';
  const alone = time || view?.kind === 'path';
  const lit = useMemo(() => {
    const tables = card?.node?.parts?.find((p) => p.name === page)?.tables;
    if (tables && !alone) return tilesOf(view!, pathOf(all!, card!.key, tables));
    // everything here is about the one that is followed
    if (!card || (view!.kind === 'follow' && card.key === centre)) return null;
    if (!alone) return tilesOf(view!, pathThrough(all!, card.key));
    return new Set([...reach(view!, card.index, 'in').keys(), ...reach(view!, card.index, 'out').keys()]);
  }, [view, card?.key, centre, page]);
  const hits = useMemo(() => {
    // the path of a selected table comes before a state
    if (!view || !filter.size || lit) return null;
    // what waits for a failure is part of it
    const states = filter.has('failed') ? new Set([...filter, 'blocked' as const]) : filter;
    const found = new Set(counted.filter((t) => isIn(t, states)).map((t) => t.key));
    // along time there are also steps that write no table
    const passes = view.tiles.filter(({ key, status, more }) =>
      more
        ? more.keys.some((k) => found.has(k)) ||
          (time && [...more.statuses.keys()].some((s) => states.has(s)))
        : found.has(key) || (time && states.has(status)),
    );
    return new Set(passes.map((t) => t.index));
  }, [view, filter, counted, lit]);
  return { picked, card, lit, hits };
}
