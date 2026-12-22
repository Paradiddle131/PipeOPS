import { useRef, useState, type ReactNode } from 'react';
import { Hint } from './Hint.tsx';

interface Props {
  name: string;
  tip: ReactNode;
  /** The way it moves. */
  axis: 'x' | 'y';
  /** Where the edge is in the window, and between which places it can go. */
  at: number;
  range: [least: number, most: number];
  className: string;
  style?: React.CSSProperties;
  onTo: (px: number) => void;
  /** Two presses. */
  onReset: () => void;
}

/** An edge that can be dragged, or moved with the arrow keys. */
export function Grip({ name, tip, axis, at, range, className, style, onTo, onReset }: Props) {
  /** How far from its middle it was taken, so that it does not jump to the pointer. */
  const held = useRef(0);
  const [least, most] = range;
  const to = (px: number) => onTo(Math.max(least, Math.min(most, px)));
  const of = (e: React.PointerEvent) => (axis === 'x' ? e.clientX : e.clientY);
  const keys: Record<string, number> =
    axis === 'x' ? { ArrowLeft: -1, ArrowRight: 1 } : { ArrowUp: -1, ArrowDown: 1 };
  return (
    <Hint side={axis === 'x' ? 'left' : 'top'} tip={tip}>
      <div
        className={`grip ${axis} ${className}`}
        role="separator"
        aria-orientation={axis === 'x' ? 'vertical' : 'horizontal'}
        aria-label={name}
        aria-valuemin={Math.round(least)}
        aria-valuemax={Math.round(most)}
        aria-valuenow={Math.round(at)}
        tabIndex={0}
        style={style}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          held.current = of(e) - at;
        }}
        onPointerMove={(e) => e.buttons && to(of(e) - held.current)}
        onDoubleClick={onReset}
        onKeyDown={(e) => {
          const way = keys[e.key];
          if (!way) return;
          e.preventDefault();
          e.stopPropagation();
          to(at + way * 56);
        }}
      />
    </Hint>
  );
}

/** A size someone chose, still there on the next visit where the browser allows that. */
export function useKept<T>(name: string, first: T): [T, (next: T) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      return (JSON.parse(localStorage.getItem(name) ?? 'null') as T | null) ?? first;
    } catch {
      return first;
    }
  });
  const keep = (next: T) => {
    setValue(next);
    try {
      localStorage.setItem(name, JSON.stringify(next));
    } catch {
      // a private window, where it lasts as long as the page
    }
  };
  return [value, keep];
}
