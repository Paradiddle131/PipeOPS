import { useRef } from 'react';
import { Hint } from './Hint.tsx';

/** Pulls a card on a phone by its head: up or a press shows all of it, down folds it, and down again puts it away. */
export function usePull(open: boolean, onOpen: (open: boolean) => void, onClose: () => void) {
  const from = useRef<number | null>(null);
  return {
    onPointerDown: (e: React.PointerEvent) => {
      const at = (e.target as Element).closest('.pull, .head');
      from.current = at ? e.clientY : null;
      if (at?.matches('.pull')) at.setPointerCapture(e.pointerId);
    },
    onPointerUp: (e: React.PointerEvent) => {
      const way = e.clientY - (from.current ?? e.clientY);
      if (Math.abs(way) < 20) {
        if (from.current !== null && !(e.target as Element).closest('button')) onOpen(!open);
      } else if (way < 0) onOpen(true);
      else if (open) onOpen(false);
      else onClose();
    },
    onClickCapture: (e: React.MouseEvent) => {
      // a pull ends in a click too
      if (from.current !== null && Math.abs(e.clientY - from.current) >= 20 && e.detail) e.stopPropagation();
      from.current = null;
    },
  };
}

/** The upper edge of a card on a phone. */
export const Pull = ({ open, onOpen }: { open: boolean; onOpen: (open: boolean) => void }) => (
  <Hint side="top" tip="Pull up for more, down to put it away">
    <button
      className="pull"
      aria-expanded={open}
      aria-label={open ? 'Show less' : 'Show more'}
      onClick={() => onOpen(!open)}
    />
  </Hint>
);
