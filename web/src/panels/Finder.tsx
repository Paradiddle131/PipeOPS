import { Dialog } from '@base-ui/react/dialog';
import { Search, X } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { STAGE_LABEL, STATUS_LABEL, STATUSES, type View } from '../graph/types.ts';
import { Name } from './Cards.tsx';
import { TileIcon } from './TileIcon.tsx';

const SHOWN = 30;

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  all: View;
  onFind: (key: string) => void;
}

/** Finds tables by name, domain, layer or state. Failures come first. */
export function Finder({ open, onOpenChange, all, onFind }: Props) {
  const [words, setWords] = useState('');
  const [at, setAt] = useState(0);
  const [shown, setShown] = useState(SHOWN);
  useEffect(() => {
    if (!open) return;
    setWords('');
    setAt(0);
    setShown(SHOWN);
  }, [open]);
  const found = useMemo(() => {
    if (!open) return [];
    const parts = words.toLowerCase().split(/\s+/).filter(Boolean);
    return all.tiles
      .filter((t) => {
        const text = `${t.name} ${t.domain} ${STAGE_LABEL[t.stage]} ${STATUS_LABEL[t.status]}`.toLowerCase();
        return parts.every((p) => text.includes(p));
      })
      .sort((a, b) => STATUSES.indexOf(a.status) - STATUSES.indexOf(b.status) || b.feeds - a.feeds);
  }, [open, words, all]);

  function press(e: React.KeyboardEvent) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step) {
      e.preventDefault();
      setAt((i) => Math.max(0, Math.min(Math.min(shown, found.length) - 1, i + step)));
    } else if (e.key === 'Enter' && found[at]) onFind(found[at].key);
  }
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Backdrop className="veil" />
        <Dialog.Popup className="finder">
          <Dialog.Title className="unseen">Find a table</Dialog.Title>
          <div className="query">
            <Search size={19} />
            <input
              autoFocus
              autoComplete="off"
              aria-label="Find a table"
              placeholder="Find a table"
              value={words}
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
          <ul>
            {found.slice(0, shown).map((t, i) => (
              <li key={t.key}>
                <button aria-current={i === at} onClick={() => onFind(t.key)}>
                  <TileIcon tile={t} size={32} />
                  <span>
                    <Name>{t.name}</Name>
                  </span>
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
