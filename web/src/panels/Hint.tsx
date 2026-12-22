import { Tooltip } from '@base-ui/react/tooltip';
import { useEffect, useRef, useState, type ReactElement, type ReactNode } from 'react';

interface Props {
  tip: ReactNode;
  /** There is nothing to press for, so a press tells more as well. */
  tells?: boolean;
  side?: 'top' | 'right' | 'bottom' | 'left';
  children: ReactElement<Record<string, unknown>>;
}

/** Says more about a control: on hover, on focus, and on a long press by touch, which then does not count as a press. */
export function Hint({ tip, tells, side = 'bottom', children }: Props) {
  const [open, setOpen] = useState(false);
  const held = useRef(false);
  const timer = useRef(0);
  const from = useRef({ x: 0, y: 0 });
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (!open || !held.current) return;
    const close = () => {
      held.current = false;
      setOpen(false);
    };
    addEventListener('pointerdown', close, { capture: true, once: true });
    return () => removeEventListener('pointerdown', close, { capture: true });
  }, [open]);

  const stop = () => clearTimeout(timer.current);
  return (
    <Tooltip.Root
      open={open}
      onOpenChange={(next, about) => {
        // Escape closes this and what it was meant for
        about.allowPropagation();
        if (!held.current) setOpen(next);
      }}
    >
      <Tooltip.Trigger
        delay={180}
        render={children}
        onPointerDown={(e: React.PointerEvent) => {
          if (e.pointerType === 'mouse') return;
          stop();
          from.current = { x: e.clientX, y: e.clientY };
          timer.current = window.setTimeout(() => {
            held.current = true;
            setOpen(true);
          }, 420);
        }}
        onPointerMove={(e: React.PointerEvent) => {
          // a finger that drags does not ask
          if (Math.hypot(e.clientX - from.current.x, e.clientY - from.current.y) > 9) stop();
        }}
        onPointerUp={stop}
        onPointerCancel={stop}
        onPointerLeave={stop}
        onContextMenu={(e: React.MouseEvent) => e.preventDefault()}
        onClickCapture={(e: React.MouseEvent) => {
          if (!held.current) {
            if (tells) setOpen((held.current = true));
            return;
          }
          e.preventDefault();
          e.stopPropagation();
        }}
      />
      <Tooltip.Portal>
        <Tooltip.Positioner side={side} sideOffset={8} collisionPadding={8} className="over">
          <Tooltip.Popup className="tip">{tip}</Tooltip.Popup>
        </Tooltip.Positioner>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}
