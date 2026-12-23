import { Dialog } from '@base-ui/react/dialog';
import { Search, X } from 'lucide-react';
import { useEffect, useMemo, useRef, useState, type RefObject } from 'react';
import type { Asked } from '../columns/types.ts';
import { useNumbers, type Ask, type Hit, type Within } from '../columns/useNumbers.ts';
import { whichOf } from '../columns/words.ts';
import type { Rule } from '../graph/filter.ts';
import { briefOf } from '../graph/names.ts';
import { STAGE_LABEL, STATUS_LABEL, STATUSES, type Tile, type View } from '../graph/types.ts';
import { reach } from '../graph/views.ts';
import { fewOf } from '../trace/words.ts';
import { sideOf } from './Between.tsx';
import { Facets } from './Facets.tsx';
import { Name, plural, TableName } from './Tips.tsx';
import { TileIcon } from './TileIcon.tsx';

const SHOWN = 30;
/** So many more each time someone asks. */
const MORE = 60;

interface Props {
  open: boolean;
  /** Where the keyboard goes on when nothing was picked. */
  from: RefObject<HTMLElement | null>;
  /** And where when something was, unless a mouse picked it. */
  to: () => HTMLElement | null | false;
  onOpenChange: (open: boolean) => void;
  all: View;
  /** Whether something can be left out for whoever looks. */
  cut: boolean;
  rules: Rule[];
  /** Shows only the tables that these let through. */
  onRules: (rules: Rule[]) => void;
  onFind: (key: string) => void;
  /** Opens who asks for it, with the tables it is made of. */
  onMetric: (key: string, name: string) => void;
  /** Null when nobody knows what the columns are made of. */
  onColumn: ((table: string, column: string) => void) | null;
  /** Null when nothing here can look into the warehouse. */
  ask: Ask | null;
  /** Finds only numbers, and only here. */
  within: Within | null;
  /** The table that is followed. Another one that is connected to it opens the way between them. */
  centre: string | null;
  onNumber: (asked: Asked) => void;
}
/** A column or a number that is on its own in what was found, or a table. */
interface Found {
  tile: Tile;
  column?: string;
  metric?: string;
  hit?: Hit;
  /** What is said about it, when only that has the words. */
  said?: string;
}

/** Finds numbers by what they are, tables by name, domain, layer or state, failures first, columns and metrics by name, and then all by what is said about it. */
export function Finder(props: Props) {
  const { open, from, to, onOpenChange, all, cut, rules, onRules, onFind, onMetric } = props;
  const { onColumn, ask, within, centre, onNumber } = props;
  const place = within && all.tiles[all.byKey.get(within.table)!].name;
  const near = within && [...reach(all, all.byKey.get(within.table)!, 'in').keys()].map((i) => all.tiles[i]);
  const what = within
    ? within.column
      ? `Row of ${within.column}`
      : `A number in ${place}`
    : ask
      ? 'Find a table, a column or a number'
      : onColumn
        ? 'Find a table or a column'
        : 'Find a table';
  const [words, setWords] = useState('');
  const [at, setAt] = useState(0);
  const [shown, setShown] = useState(SHOWN);
  useEffect(() => {
    if (!open) return;
    chosen.current = false;
    setAt(0);
    setShown(SHOWN);
    setRefused(null);
    if (within) setWords('');
  }, [open]);
  const numbers = useNumbers(open ? ask : null, words, within);
  /** The number whose rows are being fetched, and why that did not work. */
  const [busy, setBusy] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const named = useMemo((): Found[] => {
    if (!open || within) return [];
    const parts = words.toLowerCase().split(/\s+/).filter(Boolean);
    const whole = parts.join(' ');
    /** The very name comes first, as the map has it too, then its beginning, words in it, and the domain's name. */
    const named = (t: Tile) => {
      const names = [t.name, t.label, briefOf(t)].map((name) => name.toLowerCase());
      if (names.includes(whole)) return 3;
      if (names.some((name) => name.startsWith(whole))) return 2;
      return Number(parts.every((p) => names[0].includes(p)));
    };
    const start = centre === null ? undefined : all.byKey.get(centre)!;
    const joined = new Set(
      start === undefined ? [] : [...reach(all, start, 'in').keys(), ...reach(all, start, 'out').keys()],
    );
    const tables = all.tiles
      .filter((t) => {
        const text = `${t.name} ${t.domain} ${STAGE_LABEL[t.stage]} ${STATUS_LABEL[t.status]}`.toLowerCase();
        return parts.every((p) => text.includes(p));
      })
      .sort(
        (a, b) =>
          named(b) - named(a) ||
          Number(joined.has(b.index)) - Number(joined.has(a.index)) ||
          STATUSES.indexOf(a.status) - STATUSES.indexOf(b.status) ||
          b.feeds - a.feeds,
      )
      .map((tile) => ({ tile }));
    if (!parts.length) return tables;
    const about = (marked = '') => {
      const said = marked.replaceAll('`', '');
      const text = said.toLowerCase();
      return parts.every((p) => text.includes(p)) ? around(said, text.indexOf(parts[0])) : undefined;
    };
    const there = new Set(tables.map((t) => t.tile));
    const told = all.tiles.flatMap((tile): Found[] => {
      const said = there.has(tile) ? undefined : about(tile.node!.description);
      return said ? [{ tile, said }] : [];
    });
    // what people call it comes before columns, what dbt calls it after them
    const [own, coded, other]: Found[][] = [[], [], []];
    for (const tile of all.tiles)
      for (const { name, metric, description } of tile.node!.parts ?? []) {
        if (!metric) continue;
        const has = (text: string) => parts.every((p) => text.toLowerCase().includes(p));
        const to = has(name) ? own : has(metric) ? coded : other;
        const said = to === other ? about(description) : description;
        if (said || to !== other) to.push({ tile, metric: name, said });
      }
    if (!onColumn) return [...tables, ...own, ...coded, ...told, ...other];
    const columns = all.tiles.flatMap((tile) =>
      tile.node!.columns_unknown
        ? []
        : (tile.node!.columns ?? []).flatMap(({ name, description }): Found[] => {
            const [own, text] = [name.toLowerCase(), `${name} ${tile.name}`.toLowerCase()];
            const fits = parts.every((p) => text.includes(p)) && parts.some((p) => own.includes(p));
            const said = fits ? undefined : about(description);
            return fits || said ? [{ tile, column: name, said }] : [];
          }),
    );
    const [byName, rest] = [columns.filter((c) => !c.said), columns.filter((c) => c.said)];
    return [...tables, ...own, ...byName, ...coded, ...told, ...other, ...rest];
  }, [open, words, all, !onColumn, within, centre]);
  const found = useMemo((): Found[] => {
    const hits = (numbers.found?.hits ?? []).filter((h) => all.byKey.has(h.table));
    return [...hits.map((hit) => ({ tile: all.tiles[all.byKey.get(hit.table)!], hit })), ...named];
  }, [numbers.found, named, all]);
  const chosen = useRef(false);
  const choose = ({ tile, column, metric, hit }: Found) => {
    if (busy) return;
    if (hit) {
      setBusy(hit.hit);
      setRefused(null);
      ask!
        .follow(hit.hit)
        .then(
          (asked) => {
            chosen.current = true;
            onNumber(asked);
          },
          (e: Error) => setRefused(e.message),
        )
        .finally(() => setBusy(null));
      return;
    }
    chosen.current = true;
    if (column) onColumn!(tile.key, column);
    else if (metric) onMetric(tile.key, metric);
    else onFind(tile.key);
  };

  function press(e: React.KeyboardEvent) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step) {
      e.preventDefault();
      setAt((i) => Math.max(0, Math.min(Math.min(shown + 1, found.length) - 1, i + step)));
    } else if (e.key === 'Enter') {
      if (numbers.looking) hasty.current = true;
      // the last one leads to the rest
      else if (at === shown) setShown(shown + MORE);
      else if (found[at]) choose(found[at]);
    }
  }
  /** Enter was pressed before the answer came. */
  const hasty = useRef(false);
  useEffect(() => {
    if (hasty.current && found[at]) choose(found[at]);
    hasty.current = false;
  }, [numbers.found]);
  /** All metrics are asked for in one place, which then goes without saying. */
  const alone = all.tiles.filter((t) => t.node?.parts?.some((part) => part.metric)).length < 2;
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => void list.current?.children[at]?.scrollIntoView({ block: 'nearest' }), [at]);
  const line =
    refused || !found.length || numbers.found?.more
      ? (refused ?? lastLine(numbers, found.length, place, cut, near ?? all.tiles))
      : null;
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Backdrop className="veil" />
        <Dialog.Popup
          className="finder"
          finalFocus={() => (chosen.current ? to() || false : within ? true : from.current)}
        >
          <Dialog.Title className="unseen">{what}</Dialog.Title>
          <div className="query">
            <Search size={19} />
            <input
              autoFocus
              autoComplete="off"
              aria-label={what}
              role="combobox"
              aria-autocomplete="list"
              aria-expanded={found.length > 0}
              aria-controls="found"
              aria-activedescendant={found[at] && (at === shown ? 'found-more' : `found-${idOf(found[at])}`)}
              placeholder={!within ? what : within.column ? 'A day, a name or a number' : 'Such as 10,599.03'}
              value={words}
              // the last words are still there, and typing replaces them
              onFocus={(e) => e.target.select()}
              onKeyDown={press}
              onChange={(e) => {
                setWords(e.target.value);
                setAt(0);
                setShown(SHOWN);
                setRefused(null);
                hasty.current = false;
              }}
            />
            <Dialog.Close className="close" aria-label="Close">
              <X size={20} />
            </Dialog.Close>
          </div>
          {open && !within && (
            <Facets
              {...{ all, rules }}
              words={words.trim()}
              onRules={(next) => {
                chosen.current = true;
                onRules(next);
              }}
            />
          )}
          <div className="found">
            <ul id="found" role="listbox" aria-label="Found" ref={list}>
              {found.slice(0, shown).map(({ tile, column, metric, hit, said }, i) => (
                <li key={idOf({ tile, column, metric, hit })} role="presentation">
                  <button
                    id={`found-${idOf({ tile, column, metric, hit })}`}
                    role="option"
                    tabIndex={-1}
                    aria-selected={i === at}
                    aria-busy={!!hit && busy === hit.hit}
                    onClick={() => choose({ tile, column, metric, hit })}
                  >
                    <TileIcon tile={tile} size={32} />
                    <span>
                      {hit || column || metric ? (
                        <Name>{hit ? whichOf(hit) || 'One row' : (column ?? metric)!}</Name>
                      ) : (
                        <TableName of={tile} />
                      )}
                      {hit && (
                        <small>{busy === hit.hit ? 'Going to its source' : whereOf(hit, tile, within)}</small>
                      )}
                      {(column || (metric && !(said && alone))) && (
                        <small>
                          <TableName of={tile} />
                        </small>
                      )}
                      {centre && !hit && !column && !metric && !said && (
                        <small>{sideOf(all, centre, tile)}</small>
                      )}
                      {said && (
                        <small className="said" title={said}>
                          {said}
                        </small>
                      )}
                    </span>
                    {!hit && <span className="unseen">{tile.domain}</span>}
                  </button>
                </li>
              ))}
              {found.length > shown && (
                <li role="presentation">
                  <button
                    id="found-more"
                    role="option"
                    tabIndex={-1}
                    aria-selected={at === shown}
                    className="further"
                    onClick={() => setShown(shown + MORE)}
                  >
                    See {(found.length - shown).toLocaleString('en')} more
                  </button>
                </li>
              )}
            </ul>
            {numbers.addUp && (
              <button className="further" onClick={numbers.addUp}>
                {numbers.looking ? 'Looking' : 'Look for a total of many rows'}
              </button>
            )}
            <p role="status" className={line ? 'none' : 'unseen'}>
              {line ?? `${found.length} found`}
            </p>
          </div>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** An id for the page, which may have no spaces in it. */
const idOf = ({ tile, column, metric, hit }: Found) =>
  encodeURIComponent(hit?.hit ?? `${tile.key}|${column}|${metric}`);

/** The words that were looked for, and a few around them. */
function around(said: string, at: number) {
  const from = at < 24 ? 0 : said.lastIndexOf(' ', at - 12) + 1;
  return (from ? '… ' : '') + said.slice(from);
}

const whereOf = ({ column, over }: Hit, tile: Tile, within: Within | null) => {
  const what = column === '*' ? 'the row itself' : over ? `${column} added up` : column;
  return [(over || !within?.column) && what, within?.table !== tile.key && tile.name]
    .filter(Boolean)
    .join(' in ');
};

/** What the list can't say: that there is nothing, or more. */
function lastLine(
  { wanted, looking, found }: ReturnType<typeof useNumbers>,
  some: number,
  place: string | null,
  cut: boolean,
  tiles: Tile[],
) {
  if (found?.error) return `${found.error}.`;
  if (some) return 'There are more. Type to find them.';
  if (looking) return 'Looking';
  const silent = found?.silent ? ` ${plural(found.silent, 'table')} gave no answer.` : '';
  if (place && !wanted) return `Type a number you see in ${place}.`;
  if (wanted) {
    // said to everyone who may see less than all, so it does not tell whether something is hidden
    const open = cut ? 'what is open to you of ' : '';
    const closed = tiles.filter((t) => t.node?.restricted);
    const owners = [...new Set(closed.flatMap((t) => t.node!.owner ?? []))];
    const ask = owners.length ? `, ask ${fewOf(owners, 3)}` : '';
    const shut = closed.length ? ` ${plural(closed.length, 'table')} closed to you${ask}.` : '';
    if (found?.vague) return `No row has it. Totals that fit can be chance, with so few digits.${silent}`;
    const here = place
      ? `Not in ${open}${place}, as a row or a total over days.`
      : `Not in ${open}the tables behind dashboards and files, as a row or a total over days. To look in another one, open it.`;
    return here + shut + silent;
  }
  return 'No table or column is called that.';
}
