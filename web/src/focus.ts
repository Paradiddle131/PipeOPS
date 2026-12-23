import { useCallback, useEffect, useRef } from 'react';

const STEER = /^(Tab|Enter| |Arrow.*)$/;
const lost = () => !document.activeElement || document.activeElement === document.body;
const focus = (to: Element | null | undefined) => {
  if (!(to instanceof HTMLElement) || !to.isConnected || to.closest('[inert]')) return false;
  to.focus({ preventScroll: to.matches('.stage, .card') });
  return !lost();
};
/** Where the keyboard belongs: all runs while they cover the map, or else the card it was in, or else the map. */
const home = (inCard = false) =>
  document.querySelector<HTMLElement>('.runs-map') ??
  ((inCard && document.querySelector<HTMLElement>('.card')) || document.querySelector<HTMLElement>('.stage'));

/**
 * Whoever steers by keyboard never loses the place: when what had the focus goes away, the focus goes to what opened
 * instead. With a mouse nothing happens. Returns where the focus belongs, for whoever steers by keyboard.
 */
export function useFocus() {
  const steers = useRef(false);
  const last = useRef<{ at: Element; before: Element | null; inCard: boolean } | null>(null);
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      if (STEER.test(e.key)) steers.current = true;
    };
    const point = () => void (steers.current = false);
    const arrive = ({ target }: FocusEvent) => {
      // what floats over the page gives the focus back by itself
      last.current =
        target instanceof Element && target.closest('main')
          ? { at: target, before: target.previousElementSibling, inCard: !!target.closest('.card') }
          : null;
    };
    const look = () => {
      if (!steers.current || !last.current || !lost()) return;
      const { at, before, inCard } = last.current;
      // it is still there, and somebody took the focus away on purpose
      if (at.isConnected && !at.closest('[inert]')) return;
      // after the last of a row that got longer
      if (!focus(before)) focus(home(inCard));
    };
    const changes = new MutationObserver(look);
    changes.observe(document.body, { childList: true, subtree: true, attributeFilter: ['inert'] });
    addEventListener('keydown', press, true);
    addEventListener('pointerdown', point, true);
    addEventListener('focusin', arrive);
    return () => {
      changes.disconnect();
      removeEventListener('keydown', press, true);
      removeEventListener('pointerdown', point, true);
      removeEventListener('focusin', arrive);
    };
  }, []);
  return useCallback(() => steers.current && home(), []);
}
