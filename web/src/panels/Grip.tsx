import { useRef, useState, type ReactNode } from 'react';
import { Hint } from './Hint.tsx';
import { scale as shownAt } from '../size.ts';

interface Props {
  name: string;
  tip: ReactNode;
  /** The way it moves. */
  axis: 'x' | 'y';
  /** The size it sets, and between which sizes that can go. */
  at: number;
  range: [least: number, most: number];
  /** How many pixels the edge moves for one more. Below zero when it grows the other way. */
  scale?: () => number;
  className: string;
  style?: React.CSSProperties;
  onTo: (size: number, byKey: boolean) => void;
  /** Two presses. */
  onReset: () => void;
}

/** An edge that can be dragged, or moved with the arrow keys. */
export function Grip(props: Props) {
  const { name, tip, axis, at, range, scale = () => 1, className, style, onTo, onReset } = props;
  const held = useRef({ px: 0, at, scale: 1 });
  const [least, most] = range;
  const to = (size: number, byKey = false) => onTo(Math.max(least, Math.min(most, size)), byKey);
  const of = (e: React.PointerEvent) => (axis === 'x' ? e.clientX : e.clientY) / shownAt();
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
          held.current = { px: of(e), at, scale: scale() };
        }}
        onPointerMove={(e) => {
          const { px, at, scale } = held.current;
          if (e.currentTarget.hasPointerCapture(e.pointerId)) to(at + (of(e) - px) / scale);
        }}
        onDoubleClick={onReset}
        onKeyDown={(e) => {
          const way = keys[e.key];
          if (!way) return;
          e.preventDefault();
          e.stopPropagation();
          to(at + (way * 56) / scale(), true);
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
