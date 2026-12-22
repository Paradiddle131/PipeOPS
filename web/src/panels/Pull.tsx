import { useRef } from 'react';
import { Hint } from './Hint.tsx';

interface Props {
  open: boolean;
  onOpen: (open: boolean) => void;
  /** Pulled down when there is nothing left to fold. */
  onClose: () => void;
}

/** The upper edge of a card on a phone: up shows all of it, down folds it, and down again puts it away. */
export function Pull({ open, onOpen, onClose }: Props) {
  const from = useRef<number | null>(null);
  return (
    <Hint side="top" tip="Pull up for more, down to put it away">
      <button
        className="pull"
        aria-expanded={open}
        aria-label={open ? 'Show less' : 'Show more'}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          from.current = e.clientY;
        }}
        onPointerUp={(e) => {
          const way = e.clientY - (from.current ?? e.clientY);
          if (Math.abs(way) < 20) return;
          from.current = null;
          if (way < 0) onOpen(true);
          else if (open) onOpen(false);
          else onClose();
        }}
        onClick={() => {
          // a pull ends in a click too
          if (from.current !== null) onOpen(!open);
          from.current = null;
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') from.current = 0;
        }}
      />
    </Hint>
  );
}
