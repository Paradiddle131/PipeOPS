import { describe, expect, test } from 'vitest';
import {
  BUTTONS,
  fitting,
  layout,
  quiet,
  NAME,
  READABLE,
  slotsFor,
  spread,
  type Picture,
} from '../../src/canvas/layout.ts';
import { pageSlots, withGuests } from '../../src/canvas/phone.ts';
import { briefOf } from '../../src/graph/names.ts';
import { narrow } from '../../src/graph/filter.ts';
import { followView, platformView } from '../../src/graph/views.ts';
import type { View } from '../../src/graph/types.ts';
import { example, graph, room } from './helpers.ts';

const SCREENS = { desktop: { width: 1290, height: 690 }, phone: { width: 374, height: 590 } };
const all = example('made-up-700');
const busiest = all.tiles.reduce((a, b) => (b.in.length + b.out.length > a.in.length + a.out.length ? b : a));
const VIEWS = {
  'corner shop': example('corner-shop'),
  platform: platformView(all, room(8)),
  'opened group': platformView(all, room(8, { opened: new Map([['Sales|staging', 1]]) })),
  'with reasons': platformView(
    { ...all, tiles: all.tiles.map((t, i) => (i % 3 ? t : { ...t, why: { text: 'no answer', waits: 2 } })) },
    room(8, { opened: new Map([['Sales|staging', 1]]) }),
  ),
  domain: platformView(narrow(all, [{ field: 'domain', value: 'Sales' }]), room(10)),
  follow: followView(all, busiest.key, 2, 2, room(10)),
};

function closest({ boxes }: Picture): number {
  let least = Infinity;
  boxes.forEach((a, i) =>
    boxes.slice(i + 1).forEach((b) => {
      const [x, y] = [Math.abs(a.x - b.x), Math.abs(a.y - b.y)];
      least = Math.min(least, Math.max(x - (a.width + b.width) / 2, y - (a.height + b.height) / 2));
    }),
  );
  return least;
}

describe.each(Object.entries(SCREENS))('on a %s', (_, screen) => {
  test.each(Object.entries(VIEWS))('%s: every tile has its own place', (_, view) => {
    const picture = layout(view, screen);
    expect(picture.boxes.filter(Boolean)).toHaveLength(view.tiles.length);
    expect(closest(picture)).toBeGreaterThan(0);
  });

  test.each(Object.entries(VIEWS))('%s: ribbons stay on the edge of their tiles', (_, view) => {
    const { ports, boxes, vertical } = layout(view, screen);
    const edge = vertical ? 'width' : 'height';
    for (const l of view.links) {
      expect(Math.abs(ports[l.index].from)).toBeLessThan(boxes[l.from][edge] / 2);
      expect(Math.abs(ports[l.index].to)).toBeLessThan(boxes[l.to][edge] / 2);
    }
  });
});

describe('page by page on a phone', () => {
  const paged = Object.entries(VIEWS).filter(([, view]) => layout(view, SCREENS.phone, {}, 'pages').pages);

  test('only what does not fit on one screen gets pages', () => {
    expect(paged.map(([name]) => name)).toEqual(['platform', 'opened group', 'with reasons']);
  });

  test.each(paged)('%s: every table has its own place on the page of its domain', (_, view) => {
    const { boxes, lanes, pages } = layout(view, SCREENS.phone, {}, 'pages');
    expect(closest({ boxes } as Picture)).toBeGreaterThan(0);
    expect(pages!.zoom * NAME).toBeGreaterThanOrEqual(READABLE);
    for (const t of view.tiles) {
      const { at } = lanes.find((lane) => lane.domain === t.domain)!;
      const { x, width } = boxes[t.index];
      expect(Math.abs(x - at) + width / 2).toBeLessThan(SCREENS.phone.width / pages!.zoom / 2);
    }
  });

  test.each([...paged, ['pplk8s', platformView(example('pplk8s'), room(8), true)] as const])(
    '%s: a page also shows what feeds it and what reads it, on free places',
    (name, view) => {
      const { boxes, regions, pages } = layout(view, SCREENS.phone, {}, 'pages');
      const shown = pages!.sheets.map(({ tiles, guests, links, ports }, page) => {
        const own = new Set(tiles);
        const all = withGuests(boxes, guests);
        const on = [...tiles, ...guests.keys()];
        expect(closest({ boxes: on.map((i) => all[i]) } as Picture)).toBeGreaterThan(0);
        for (const [i, { x, y, width, height }] of guests) {
          expect(own.has(i)).toBe(false);
          expect(links.some((l) => l.from === i || l.to === i)).toBe(true);
          expect(Math.abs(x - pages!.stops[page]) + width / 2).toBeLessThan(pages!.stops[0]);
          const band = regions.find((r) => r.stage === view.tiles[i].stage)!;
          expect(y - height / 2).toBeGreaterThan(band.y);
          expect(y + height / 2).toBeLessThan(band.y + band.height);
        }
        for (const l of links) {
          expect(Math.abs(ports[l.index].from)).toBeLessThan(all[l.from].width / 2);
          expect(Math.abs(ports[l.index].to)).toBeLessThan(all[l.to].width / 2);
        }
        return guests.size;
      });
      // the largest have no room left for them
      if (name === 'pplk8s') expect(shown.filter(Boolean).length).toBeGreaterThan(shown.length / 2);
    },
  );

  test('all layers of a page fit between the bars of a browser on an iPhone, also with a table that says why', () => {
    const why = { text: 'no answer', waits: 2 };
    const failed = { ...all, tiles: all.tiles.map((t, i) => (i % 40 ? t : { ...t, why })) };
    const screen = { width: 393, height: 659 - 122 - BUTTONS };
    const view = platformView(failed, room(pageSlots(screen), { double: true }));
    const { regions, pages } = layout(view, screen, {}, 'pages');
    const last = regions[regions.length - 1];
    // the last plate may touch the buttons
    expect((last.y + last.height) * pages!.zoom).toBeLessThan(screen.height + 16);
    for (const cell of new Set(view.tiles.map((t) => t.cell))) {
      const tiles = view.tiles.filter((t) => t.cell === cell);
      expect(tiles.length + tiles.filter((t) => t.why).length).toBeLessThanOrEqual(6);
    }
  });

  test('with a row of filters above it a page has fewer rows, and still ends above the buttons', () => {
    const screen = { width: 393, height: 659 - 122 - 50 - BUTTONS };
    const { regions, pages } = layout(
      platformView(all, room(pageSlots(screen), { double: true })),
      screen,
      {},
      'pages',
    );
    const last = regions[regions.length - 1];
    expect((last.y + last.height) * pages!.zoom).toBeLessThan(screen.height + 16);
  });

  test('two guests of one name have their full names', () => {
    const tables = ['stg_shop__payments', 'stg_bank__payments'].map((id, i) => ({
      id,
      stage: 'staging' as const,
      domain: `from ${i}`,
    }));
    const others = Array.from({ length: 12 }, (_, i) => ({
      id: `t${i}`,
      stage: 'raw' as const,
      domain: `d${i}`,
    }));
    // too many to share a page with others
    const marts = ['total', 'a', 'b', 'c', 'd'].map((id) => ({ id, stage: 'mart' as const, domain: 'all' }));
    const g = graph(
      [...tables, ...others, ...marts],
      tables.map(({ id }) => `${id}>total`),
    );
    const view = platformView(g, room(6), true);
    const { sheets } = layout(view, SCREENS.phone, {}, 'pages').pages!;
    const { index } = view.tiles.find((t) => t.name === 'total')!;
    const { guests } = sheets.find((s) => s.tiles.includes(index))!;
    expect([...guests.values()].map((g) => g.label).sort()).toEqual(tables.map((t) => t.id).sort());
  });

  test.each(paged)('%s: all of it is on one screen as numbers', (_, view) => {
    const picture = layout(view, SCREENS.phone, {}, 'whole');
    const { all, zoom } = spread(picture, SCREENS.phone);
    expect(zoom).toBeGreaterThanOrEqual(READABLE / NAME - 0.001);
    expect(all.width).toBeGreaterThan(all.height / 3);
    expect(new Set(picture.blocks.map((b) => b.cell)).size).toBe(new Set(view.tiles.map((t) => t.cell)).size);
    for (const { cell, box } of picture.blocks)
      for (const t of view.tiles.filter((t) => t.cell === cell))
        expect(Math.abs(picture.boxes[t.index].y - box.y)).toBeLessThan(box.height / 2);
  });

  const seventeen = Array.from({ length: 17 }, (_, i) => ({
    id: `t${i}`,
    stage: 'raw' as const,
    domain: `d${i}`,
  }));

  test('small domains share a page side by side, and a large one has its own', () => {
    const large = Array.from({ length: 5 }, (_, i) => ({ id: `l${i}`, stage: 'raw' as const, domain: 'd4' }));
    const view = platformView(graph([...seventeen, ...large], []), room(6), true);
    const { boxes, lanes, pages } = layout(view, SCREENS.phone, {}, 'pages');
    const { of, stops } = pages!;
    const own =
      of[lanes.findIndex((lane) => lane.domain === view.tiles.find((t) => t.name === 'l0')!.domain)];
    expect(of.filter((page) => page === own)).toHaveLength(1);
    expect(stops.length).toBeLessThan(12);
    expect(Math.max(...stops.map((_, page) => of.filter((p) => p === page).length))).toBeGreaterThan(1);
    expect(closest({ boxes } as Picture)).toBeGreaterThan(0);
    for (const t of view.tiles) {
      const page = of[lanes.findIndex((lane) => lane.domain === t.domain)];
      const { x, width } = boxes[t.index];
      expect(Math.abs(x - stops[page]) + width / 2).toBeLessThan(stops[0]);
    }
  });

  test('seventeen domains are on one screen as numbers', () => {
    const view = platformView(graph(seventeen, []), room(6), true);
    const { lanes, pages } = layout(view, SCREENS.phone, {}, 'whole');
    expect(lanes.reduce((sum, lane) => sum + lane.size, 0) * pages!.zoom).toBeLessThanOrEqual(
      SCREENS.phone.height + 1,
    );
  });

  test('a long name gets a row of its own when there is room below', () => {
    const name = 'a_table_with_quite_a_long_name';
    const many = Array.from({ length: 14 }, (_, i) => ({
      id: `some_table_of_its_own_${i}`,
      stage: 'raw' as const,
      domain: `d${i}`,
    }));
    const g = graph(
      [...many, { id: name, stage: 'mart', domain: 'd0' }, { id: 'b', stage: 'mart', domain: 'd0' }],
      [],
    );
    const view = platformView(g, room(6), true);
    const { boxes, pages } = layout(view, SCREENS.phone, {}, 'pages');
    expect(pages).toBeDefined();
    const [long, short] = [name, 'b'].map((id) => boxes[view.tiles.find((t) => t.name === id)!.index]);
    expect(long.x).toBe(short.x);
    expect(long.y).not.toBe(short.y);
  });
});

test('data flows right on a wide screen and down on a tall one', () => {
  const g = graph(
    [
      { id: 'a', stage: 'raw' },
      { id: 'b', stage: 'mart' },
    ],
    ['a>b'],
  );
  const [wide, tall] = [layout(g, SCREENS.desktop).boxes, layout(g, SCREENS.phone).boxes];
  expect(wide[1].x).toBeGreaterThan(wide[0].x);
  expect(tall[1].y).toBeGreaterThan(tall[0].y);
});

test('tables of one stage that feed each other also flow right', () => {
  const nodes = ['c', 'b', 'a', 'd', 'e'].map((id) => ({ id, stage: 'mart' as const }));
  const g = graph([{ id: 'raw', stage: 'raw' }, ...nodes], ['raw>a', 'a>b', 'b>c', 'raw>d', 'raw>e']);
  const view = platformView(g, room(10));
  const { boxes, regions } = layout(view, SCREENS.desktop);
  const [a, b, c] = ['a', 'b', 'c'].map((id) => boxes[view.byKey.get(id)!].x);
  expect(a).toBeLessThan(b);
  expect(b).toBeLessThan(c);
  expect(regions).toHaveLength(2);
});

test.each(Object.entries(SCREENS))('a stage folded into lines on a %s still flows forwards', (_, screen) => {
  const ids = Array.from({ length: 30 }, (_, i) => `t${(i * 7) % 30}`);
  const feeds = ids.flatMap((id) =>
    ids.filter((o) => Number(o.slice(1)) > Number(id.slice(1))).map((o) => `${id}>${o}`),
  );
  const g = graph(
    ids.map((id) => ({ id, stage: 'mart' as const })),
    feeds,
  );
  const view = platformView(g, room(12));
  const { boxes, vertical } = layout(view, screen);
  const along = (tile: number) => (vertical ? boxes[tile].y : boxes[tile].x);
  const named = view.links.filter((l) => !view.tiles[l.from].more && !view.tiles[l.to].more);
  expect(named.length).toBeGreaterThan(5);
  expect(named.filter((l) => along(l.to) < along(l.from) - 1)).toEqual([]);
});

test('a phone held upright keeps its layers above each other, however little a run leaves of it', () => {
  const g = graph(
    [
      { id: 'a', stage: 'staging' },
      { id: 'b', stage: 'mart' },
    ],
    ['a>b'],
  );
  const view = platformView(g, room(12));
  const left = { width: 377, height: 330 };
  expect(layout(view, left).vertical).toBe(false);
  expect(layout(view, { ...left, tall: true }).vertical).toBe(true);
});

test('a loop still gets a picture', () => {
  const g = graph(
    [
      { id: 'a', stage: 'staging' },
      { id: 'b', stage: 'staging' },
    ],
    ['a>b', 'b>a'],
  );
  const boxes = layout(followView(g, 'a', 3, 3, room(10)), SCREENS.desktop).boxes;
  expect(boxes.every((b) => Number.isFinite(b.x) && Math.abs(b.x) < 5000)).toBe(true);
});

test('a stage is as wide as its names need, and a width someone chose moves only what comes after it', () => {
  const g = graph(
    [
      { id: 'a', stage: 'raw' },
      { id: 'a_much_longer_name_than_a', stage: 'staging' },
      { id: 'b', stage: 'mart' },
    ],
    ['a>a_much_longer_name_than_a', 'a_much_longer_name_than_a>b'],
  );
  const view = { ...g, kind: 'lanes' as const, tiles: g.tiles.map((t) => ({ ...t, cell: t.stage })) };
  const boxes = (chosen = {}) => {
    const all = layout(view, SCREENS.desktop, chosen).boxes;
    return ['a', 'a_much_longer_name_than_a', 'b'].map((id) => all[view.byKey.get(id)!]);
  };
  const [raw, staging, mart] = boxes();
  expect(staging.width).toBeGreaterThan(raw.width + 80);
  const wider = boxes({ staging: staging.width + 100 });
  expect(wider[0]).toEqual(raw);
  expect(wider[1].width).toBe(staging.width + 100);
  expect(wider[2].x).toBe(mart.x + 100);
});

test('as many names are shown per group as fit on the screen, and small domains leave room to large ones', () => {
  const laptop = { width: 1120, height: 522 };
  expect(slotsFor(Array(8).fill(20), laptop)).toBe(3);
  expect(slotsFor(Array(8).fill(20), SCREENS.desktop)).toBe(4);
  expect(slotsFor([20, 2, 2, 2, 2, 2, 2, 20], SCREENS.desktop)).toBe(8);
  // seventeen domains only fit with one name less, and with forty that would not help
  expect(slotsFor(Array(17).fill(5), { width: 1282, height: 702 })).toBe(2);
  expect(slotsFor(Array(40).fill(5), { width: 1282, height: 702 })).toBe(3);
  // the second line of a table that says what went wrong takes a place too
  expect(slotsFor([8, 8, 8], { width: 1120, height: 460 })).toBe(8);
  expect(slotsFor([8, 8, 8], { width: 1120, height: 460 }, [0, 8, 3])).toBe(7);
});

test('a layer that is folded away is narrow, keeps its links and gives its room to the others', () => {
  const usual = platformView(all, room(8));
  const shut = platformView(all, room(8, { shut: new Set(['raw']) }));
  const raw = shut.tiles.filter((t) => t.stage === 'raw');
  expect(raw.every((t) => t.more?.all && t.in.length && t.out.length)).toBe(true);
  expect(raw.flatMap((t) => t.more!.keys).length).toBe(all.tiles.filter((t) => t.stage === 'raw').length);
  const widths = (view: View) => {
    const { layers } = layout(view, { width: 760, height: 600 });
    const of = (raw: boolean) => layers!.filter((l) => (l.stage === 'raw') === raw).map((l) => l.width);
    return { raw: of(true)[0], others: of(false).reduce((a, b) => a + b) };
  };
  expect(widths(shut).raw).toBeLessThan(widths(usual).raw / 2);
  expect(widths(shut).others).toBeGreaterThan(widths(usual).others);
  // who asks for one of its tables sees that one
  const [key] = raw[0].more!.keys;
  const found = platformView(all, room(8, { shut: new Set(['raw']), pinned: [key] }));
  expect(found.tiles[found.byKey.get(key)!].cell).toBe(raw[0].cell);
});

test('links between domains wait where most groups are folded, but leave no table without any', () => {
  const large = platformView(example('made-up-700'), room(3));
  const waiting = quiet(large);
  const crosses = large.links.filter((l) => large.tiles[l.from].domain !== large.tiles[l.to].domain);
  expect(waiting.size).toBeGreaterThan(crosses.length / 2);
  const left = large.links.filter((l) => !waiting.has(l.index));
  const ends = (way: 'from' | 'to') => new Set(left.map((l) => l[way]));
  for (const t of large.tiles) {
    if (t.in.length) expect(ends('to')).toContain(t.index);
    if (t.out.length) expect(ends('from')).toContain(t.index);
  }
  expect(quiet(platformView(example('pplk8s'), room(6))).size).toBe(0);
});

test('in a small window few names are cut, and none beyond recognition', () => {
  const view = platformView(example('pplk8s'), room(3));
  const { boxes, brief } = layout(view, { width: 890, height: 520 });
  const given = view.tiles
    .filter((t) => !t.more && !t.why)
    .map((t) => boxes[t.index].width / fitting(t, brief!.has(t.stage) ? briefOf(t) : t.label));
  expect(given.length).toBeGreaterThan(50);
  expect(given.filter((part) => part < 0.98).length).toBeLessThan(given.length / 6);
  expect(Math.min(...given)).toBeGreaterThan(0.6);
});

describe.each([
  ['a phone', { width: 378, height: 562 }],
  ['a small window', { width: 976, height: 584 }],
  ['a laptop', { width: 1392, height: 744 }],
])('with one domain open on %s', (_, screen) => {
  test.each(['Sales', 'Marketing', 'Recruitment'])('the names of %s are whole and large enough', (domain) => {
    const real = example('pplk8s');
    const view = platformView(narrow(real, [{ field: 'domain', value: domain }]), room(6));
    const picture = layout(view, screen);
    const { zoom } = spread(picture, screen);
    expect(zoom * NAME).toBeGreaterThan(READABLE - 0.5);
    const cut = view.tiles.filter((t) => {
      const { width, height } = picture.boxes[t.index];
      const label = picture.brief?.has(t.stage) ? briefOf(t) : t.label;
      // eleven units a letter, beside an icon, and two lines on a high tile
      return !t.more && label.length * 11 + 53 > width * (height > 50 ? 1.8 : 1.15);
    });
    expect(cut.length).toBeLessThanOrEqual(view.tiles.length / 5);
  });
});
