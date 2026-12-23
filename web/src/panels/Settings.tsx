import { Popover } from '@base-ui/react/popover';
import { Settings as Gear, User } from 'lucide-react';
import { useState } from 'react';
import { setSize, SIZES, type Size } from '../size.ts';
import { useKept } from './Grip.tsx';
import { Hint } from './Hint.tsx';
import type { Reader } from './Views.tsx';

interface Props {
  size: Size;
  onSize: (size: Size) => void;
  /** Who signed in to open this canvas. */
  reader?: Reader;
}
const SIZE: Record<Size, [word: string, tip: string]> = {
  large: ['Large', 'The easiest to read'],
  medium: ['Medium', 'More tables on the screen'],
  small: ['Small', 'The most tables on the screen, with small names'],
};

/** What holds for the whole app on this device, whatever is on show. */
export function Settings({ size, onSize, reader }: Props) {
  return (
    <Popover.Root>
      <Hint tip="Settings, such as how large everything is">
        <Popover.Trigger className="pill square" aria-label="Settings">
          <Gear size={19} />
        </Popover.Trigger>
      </Hint>
      <Popover.Portal>
        <Popover.Positioner side="bottom" align="end" sideOffset={5} collisionPadding={8} className="over">
          <Popover.Popup className="arrange">
            <Popover.Title className="unseen">Settings</Popover.Title>
            <small>Size</small>
            <div role="group" aria-label="Size">
              {(Object.keys(SIZES) as Size[]).map((s) => (
                <Hint key={s} tip={SIZE[s][1]}>
                  <button className="chip" aria-pressed={s === size} onClick={() => onSize(s)}>
                    <span style={{ fontSize: `${SIZES[s]}em` }}>Aa</span>
                    {SIZE[s][0]}
                  </button>
                </Hint>
              ))}
            </div>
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

/** The size someone chose on this device. */
export function useSize(): [Size, (next: Size) => void] {
  const [size, keep] = useKept<Size>('size', 'large');
  useState(() => setSize(size));
  return [
    size,
    (next) => {
      setSize(next);
      keep(next);
    },
  ];
}
