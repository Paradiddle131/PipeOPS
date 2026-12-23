import { Popover } from '@base-ui/react/popover';
import { Bookmark, Check, Link, Lock, SlidersHorizontal, User, X } from 'lucide-react';
import { useRef, useState } from 'react';
import { throughSignIn, type Place } from '../address.ts';
import { useKept } from './Grip.tsx';
import { Hint } from './Hint.tsx';

interface Kept {
  name: string;
  place: Place;
  picture: string;
}
interface Props {
  /** One list per platform and per clearance, on this device only. */
  shelf: string;
  /** What is on show, in a few words. */
  name: string;
  /** Its address, without the names of secret tables. */
  place: Place;
  /** Words in the address that not everyone may know. */
  tells: string[];
  /** Whether this map still has what a view is about. */
  fits: (place: Place) => boolean;
  onOpen: (place: Place) => void;
  /** Who signed in to open this canvas. */
  reader?: Reader;
  /** Ways to arrange it, where it has any. */
  children?: React.ReactNode;
  /** It is arranged in another way than it opens. */
  changed: boolean;
}
export interface Reader {
  reader?: string;
  sign_out?: string | null;
}
const SHOWN = 6;
const SMALL = { width: 192, height: 108 };

/** The map as it is now, small. */
function picture(): string {
  const map = document.querySelector<HTMLCanvasElement>('.stage canvas');
  if (!map) return '';
  const small = Object.assign(document.createElement('canvas'), SMALL);
  const scale = Math.max(SMALL.width / map.width, SMALL.height / map.height);
  const [width, height] = [map.width * scale, map.height * scale];
  const pen = small.getContext('2d')!;
  pen.imageSmoothingQuality = 'high';
  pen.drawImage(map, (SMALL.width - width) / 2, (SMALL.height - height) / 2, width, height);
  return small.toDataURL('image/webp', 0.8);
}

/** Arranges what is on show, keeps it to come back to, and copies a link to it. */
export function Views({ shelf, name, place, tells, fits, onOpen, reader, children, changed }: Props) {
  const [kept, setKept] = useKept<Kept[]>(`views of ${shelf}`, []);
  const [words, setWords] = useState('');
  const [all, setAll] = useState(false);
  const [copied, setCopied] = useState<'no' | 'yes' | 'by hand'>('no');
  const link = useRef<HTMLInputElement>(null);
  const here = kept.filter((k) => fits(k.place));
  const shown = all ? here : here.slice(0, SHOWN);

  const address = reader?.reader ? throughSignIn(location.href) : location.href;

  const save = () => {
    const next = { name: words.trim() || name, place, picture: picture() };
    setKept([next, ...kept.filter((k) => k.name !== next.name)]);
    setWords('');
  };
  const copy = () =>
    navigator.clipboard.writeText(address).then(
      () => setCopied('yes'),
      () => {
        // a page inside another one may not write to the clipboard
        setCopied('by hand');
        requestAnimationFrame(() => link.current?.select());
      },
    );
  return (
    <Popover.Root onOpenChange={() => setCopied('no')}>
      <Hint tip={`${children ? 'Group, sort, keep' : 'Keep'} or share this view`}>
        <Popover.Trigger className="pill square" aria-label="This view" aria-pressed={changed}>
          <SlidersHorizontal size={19} />
        </Popover.Trigger>
      </Hint>
      <Popover.Portal>
        <Popover.Positioner side="bottom" align="end" sideOffset={8} collisionPadding={8} className="over">
          <Popover.Popup className="arrange views">
            <Popover.Title className="unseen">This view</Popover.Title>
            {children}
            {children && <small>Keep or share</small>}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                save();
              }}
            >
              <input
                aria-label="Name of this view"
                placeholder={name}
                value={words}
                onChange={(e) => setWords(e.target.value)}
              />
              <Hint tip="Keep it on this device">
                <button className="chip" type="submit">
                  <Bookmark size={16} />
                  Keep
                </button>
              </Hint>
              <Hint tip="Copy a link that opens this view. Secret tables are codes in it">
                <button className="chip" type="button" onClick={copy}>
                  {copied === 'yes' ? <Check size={16} /> : <Link size={16} />}
                  {copied === 'yes' ? 'Copied' : 'Link'}
                </button>
              </Hint>
            </form>
            {copied === 'by hand' && (
              <input ref={link} readOnly aria-label="Link to this view" value={address} />
            )}
            {tells.length > 0 && (
              <small className="state">
                <Lock size={14} />
                <span>The link says “{tells.join('”, “')}”, which not everyone may know</span>
              </small>
            )}
            {shown.length > 0 && (
              <ul>
                {shown.map((k) => (
                  <li key={k.name}>
                    <Popover.Close className="kept" onClick={() => onOpen(k.place)}>
                      <img src={k.picture} alt="" />
                      <span>{k.name}</span>
                    </Popover.Close>
                    <Hint tip="Forget this view">
                      <button
                        aria-label={`Forget ${k.name}`}
                        onClick={() => setKept(kept.filter((other) => other !== k))}
                      >
                        <X size={16} />
                      </button>
                    </Hint>
                  </li>
                ))}
              </ul>
            )}
            {here.length > shown.length && (
              <button className="chip" onClick={() => setAll(true)}>
                +{here.length - shown.length} more
              </button>
            )}
            {reader?.reader && (
              <small className="state">
                <User size={14} />
                <span>{reader.reader}</span>
                {reader.sign_out && <a href={reader.sign_out}>Sign out</a>}
              </small>
            )}
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
