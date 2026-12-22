import { Dialog } from '@base-ui/react/dialog';
import { Search, X } from 'lucide-react';
import { useEffect, useMemo, useRef, useState, type RefObject } from 'react';
import { domainIcon } from '../canvas/look.ts';
import type { Rule } from '../graph/filter.ts';
import { STAGE_LABEL, STATUS_LABEL, STATUSES, type Tile, type View } from '../graph/types.ts';
import { Facets } from './Facets.tsx';
import { Name } from './Tips.tsx';
import { TileIcon } from './TileIcon.tsx';

const SHOWN = 30;

interface Props {
  open: boolean;
  /** Where the keyboard goes on when nothing was picked. */
  from: RefObject<HTMLElement | null>;
  onOpenChange: (open: boolean) => void;
  all: View;
  rules: Rule[];
  /** Shows only the tables that these let through. */
  onRules: (rules: Rule[]) => void;
  onFind: (key: string) => void;
  /** Null when nobody knows what the columns are made of. */
  onColumn: ((table: string, column: string) => void) | null;
}
/** A column that is on its own in what was found, or a table. */
interface Found {
  tile: Tile;
  column?: string;
}

/** Finds tables by name, domain, layer or state, failures first, and then columns by name. */
export function Finder({ open, from, onOpenChange, all, rules, onRules, onFind, onColumn }: Props) {
  const what = onColumn ? 'Find a table or a column' : 'Find a table';
  const [words, setWords] = useState('');
  const [at, setAt] = useState(0);
  const [shown, setShown] = useState(SHOWN);
  useEffect(() => {
    if (!open) return;
    chosen.current = false;
    setAt(0);
    setShown(SHOWN);
  }, [open]);
  const found = useMemo((): Found[] => {
    if (!open) return [];
    const parts = words.toLowerCase().split(/\s+/).filter(Boolean);
    /** Words in the name count for more than the name of the domain. */
    const named = (t: Tile) => Number(parts.every((p) => t.name.toLowerCase().includes(p)));
    const tables = all.tiles
      .filter((t) => {
        const text = `${t.name} ${t.domain} ${STAGE_LABEL[t.stage]} ${STATUS_LABEL[t.status]}`.toLowerCase();
        return parts.every((p) => text.includes(p));
      })
      .sort(
        (a, b) =>
          named(b) - named(a) || STATUSES.indexOf(a.status) - STATUSES.indexOf(b.status) || b.feeds - a.feeds,
      )
      .map((tile) => ({ tile }));
    if (!onColumn || !parts.length) return tables;
    const columns = all.tiles.flatMap((tile) =>
      tile.node!.columns_unknown
        ? []
        : (tile.node!.columns ?? []).flatMap(({ name }) => {
            const [own, text] = [name.toLowerCase(), `${name} ${tile.name}`.toLowerCase()];
            const fits = parts.every((p) => text.includes(p)) && parts.some((p) => own.includes(p));
            return fits ? { tile, column: name } : [];
          }),
    );
    return [...tables, ...columns];
  }, [open, words, all, !onColumn]);
  const chosen = useRef(false);
  const choose = ({ tile, column }: Found) => {
    chosen.current = true;
    if (column) onColumn!(tile.key, column);
    else onFind(tile.key);
  };

  function press(e: React.KeyboardEvent) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step) {
      e.preventDefault();
      setAt((i) => Math.max(0, Math.min(Math.min(shown, found.length) - 1, i + step)));
    } else if (e.key === 'Enter' && found[at]) choose(found[at]);
  }
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Backdrop className="veil" />
        <Dialog.Popup className="finder" finalFocus={() => (chosen.current ? false : from.current)}>
          <Dialog.Title className="unseen">{what}</Dialog.Title>
          <div className="query">
            <Search size={19} />
            <input
              autoFocus
              autoComplete="off"
              aria-label={what}
              placeholder={what}
              value={words}
              // the last words are still there, and typing replaces them
              onFocus={(e) => e.target.select()}
              onKeyDown={press}
              onChange={(e) => {
                setWords(e.target.value);
                setAt(0);
                setShown(SHOWN);
              }}
            />
            <Dialog.Close className="close" aria-label="Close">
              <X size={20} />
            </Dialog.Close>
          </div>
          {open && (
            <Facets
              {...{ all, rules }}
              words={words.trim()}
              onRules={(next) => {
                chosen.current = true;
                onRules(next);
              }}
            />
          )}
          <ul>
            {found.slice(0, shown).map(({ tile, column }, i) => (
              <li key={`${tile.key}|${column}`}>
                <button aria-current={i === at} onClick={() => choose({ tile, column })}>
                  <TileIcon tile={tile} size={32} />
                  <span>
                    <Name>{column ?? tile.name}</Name>
                    {column && <small>{tile.name}</small>}
                  </span>
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d={domainIcon(tile.domain)} />
                  </svg>
                  <span className="unseen">{tile.domain}</span>
                </button>
              </li>
            ))}
            {found.length > shown && (
              <li>
                <button className="further" onClick={() => setShown(shown + 60)}>
                  See {(found.length - shown).toLocaleString('en')} more
                </button>
              </li>
            )}
            {!found.length && <li className="none">Nothing matches. Try part of a name, or a domain.</li>}
          </ul>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
