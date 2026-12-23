/** How large everything is drawn. A smaller size works like a larger window that is shown smaller. */
export const SIZES = { large: 1, medium: 0.87, small: 0.75 };
export type Size = keyof typeof SIZES;

let now = 1;
/** Pixels of the window for one pixel of the app, which is what a pointer or a rectangle has to be divided by. */
export const scale = () => now;
export const windowSize = () => ({ width: innerWidth / now, height: innerHeight / now });
/** What the camera and the round corners of a phone held sideways take of the window. */
export const sides = () => {
  const css = getComputedStyle(document.documentElement);
  const of = (side: string) => parseFloat(css.getPropertyValue(`--safe-${side}`)) || 0;
  return { left: of('left'), right: of('right') };
};
/** How many dots of the screen a canvas has for one pixel of the app. */
export const density = () => Math.min(2, devicePixelRatio || 1) * now;

export function setSize(size: Size) {
  now = SIZES[size] ?? 1;
  document.documentElement.style.setProperty('--size', `${now}`);
}
