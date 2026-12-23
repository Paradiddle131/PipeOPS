import {
  siApachekafka,
  siGooglebigquery,
  siGooglecloudstorage,
  siGooglesheets,
  siHubspot,
  siMetabase,
  siMongodb,
  siPostgresql,
  siShopify,
  siSnowflake,
  siStripe,
  siZendesk,
} from 'simple-icons';
import type { How } from '../columns/types.ts';
import type { Stage, Tile } from '../graph/types.ts';

/** Icons are paths on a 24 by 24 box. A `solid` one is a real logo and is filled; the rest are drawn as lines. */
export interface Icon {
  path: string;
  solid?: boolean;
}

const logo = (icon: { path: string }): Icon => ({ path: icon.path, solid: true });
const LOGOS: [RegExp, Icon][] = [
  [/postgres/i, logo(siPostgresql)],
  [/kafka/i, logo(siApachekafka)],
  [/hubspot/i, logo(siHubspot)],
  [/shopify/i, logo(siShopify)],
  [/stripe/i, logo(siStripe)],
  [/zendesk/i, logo(siZendesk)],
  [/mongo/i, logo(siMongodb)],
  [/bigquery/i, logo(siGooglebigquery)],
  [/snowflake/i, logo(siSnowflake)],
  [/metabase/i, logo(siMetabase)],
  [/google sheet/i, logo(siGooglesheets)],
  [/\bgcs\b|cloud storage/i, logo(siGooglecloudstorage)],
];

const DRAWN = {
  table: 'M3.5 5.5h17v13h-17z M3.5 10h17 M9.5 10v8.5',
  camera: 'M4 7.5h3.2L9 5h6l1.8 2.5H20v11.5H4z M12 10a3.2 3.2 0 1 0 0 6.4A3.2 3.2 0 0 0 12 10z',
  bars: 'M4 20V11 M9.3 20V4 M14.6 20v-6 M20 20V8',
  file: 'M6 2.8h8l4.5 4.5v14H6z M14 2.8v4.5h4.5 M9 13h6 M9 16.8h6',
  app: 'M12 3v3 M5 8.5h14v11H5z M9 13v1.5 M15 13v1.5 M2.5 12v4 M21.5 12v4',
  code: 'M8 6 2.5 12 8 18 M16 6l5.5 6-5.5 6 M13.5 4l-3 16',
  drum: 'M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6 M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3',
  bucket: 'M4 6h16l-2 14H6z M4 6c0-1.5 3.6-2.5 8-2.5S20 4.5 20 6',
  person:
    'M12 3.500a4 4 0 1 0 0 8 4 4 0 0 0 0-8z M4.500 20.500c0-4 3-6.500 7.500-6.500s7.500 2.500 7.500 6.500',
  boxes: 'M8 3h8v7H8z M3 13h8v7H3z M13 13h8v7h-8z',
  step: 'M4 12h13 M11.5 6l6 6-6 6',
  sum: 'M17.5 5.5V4h-11l6.5 8-6.5 8h11v-1.500',
  calc: 'M16.5 4.500c-3.200-1.200-4.500.6-5 3.500l-1.800 9c-.5 2.600-1.700 3.700-4.200 3 M7 11h8.500',
  same: 'M5 9.200h14 M5 14.800h14',
  funnel: 'M4 5h16l-6.200 7.500V20l-3.600-2.200v-5.300z',
  rows: 'M4 6h16 M4 12h16 M4 18h16',
  wait: 'M7 3h10 M7 21h10 M8 3v4l4 5-4 5v4 M16 3v4l-4 5 4 5v4',
};
const BY_KIND: Record<string, keyof typeof DRAWN> = {
  database: 'drum',
  warehouse: 'drum',
  saas: 'app',
  application: 'app',
  app: 'app',
  api: 'code',
  website: 'code',
  bucket: 'bucket',
  file_delivery: 'file',
  files: 'file',
  dataset: 'file',
  seed: 'file',
  dashboard: 'bars',
  account: 'person',
  person: 'person',
  metrics: 'sum',
  snapshot: 'camera',
  step: 'step',
  wait: 'wait',
};
const BY_STAGE: Record<Stage, keyof typeof DRAWN> = {
  source: 'drum',
  raw: 'table',
  staging: 'table',
  intermediate: 'table',
  mart: 'table',
  output: 'bars',
};

/** What was done to a column says more there than the kind of its table. */
const BY_HOW: Partial<Record<How, keyof typeof DRAWN>> = {
  identity: 'same',
  transformation: 'calc',
  aggregation: 'sum',
};

/** Words in the name of a delivery that say what its picture would. */
const SAYS: [path: string, word: RegExp][] = [
  [DRAWN.bars, /\b(dashboard|report)\b/i],
  [DRAWN.file, /\.[a-z]{3,7}$/i],
  [DRAWN.app, /\b(app|agent|automation)\b/i],
  [DRAWN.sum, /\bmetrics\b/i],
];
/** A table like most others, or a delivery that says what it is. No picture, which leaves the room to its name. */
export function isPlain(t: Tile): boolean {
  const { path } = iconOf(t);
  const said = t.stage === 'output' && !t.part && SAYS.some(([of, word]) => of === path && word.test(t.name));
  return said || path === DRAWN.table;
}

export function iconOf(t: Tile): Icon {
  if (t.part?.column === '*') return { path: DRAWN.rows };
  if (t.part?.steers) return { path: DRAWN.funnel };
  const made = t.part?.how && BY_HOW[t.part.how];
  if (made) return { path: DRAWN[made] };
  if (t.stage === 'source' || t.stage === 'output') {
    const found = LOGOS.find(([word]) => word.test(t.name));
    if (found) return found[1];
  }
  return { path: DRAWN[BY_KIND[t.kind] ?? BY_STAGE[t.stage]] };
}

/** Simple line drawings for the business domains most platforms have. */
const DOMAINS: [RegExp, string][] = [
  [
    /financ|money|billing/i,
    'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M15 8.5c-.6-1-1.7-1.5-3-1.5-1.7 0-3 .9-3 2.3 0 3.2 6 1.7 6 5 0 1.5-1.3 2.5-3 2.5-1.4 0-2.6-.6-3.2-1.7 M12 5.500v13',
  ],
  [/market|campaign/i, 'M4 10v4l3 .5 1.5 5h2.500l-1.3-4.600L19 18V6L7 9.500z M21.5 10.500v3'],
  [
    /sales|order|commerce/i,
    'M2.5 4H5l2.6 11h10.200L20.5 7.500H6 M9 20.300a1.2 1.2 0 1 0 0-2.4 1.2 1.2 0 0 0 0 2.400z M17 20.300a1.2 1.2 0 1 0 0-2.4 1.2 1.2 0 0 0 0 2.400z',
  ],
  [/customer|learner|identity/i, DRAWN.person],
  [
    /people|staff|recruit|team/i,
    'M9 5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z M2.5 19.500c.3-3.3 3-5 6.5-5s6.2 1.7 6.5 5 M15.5 5.300a3.5 3.5 0 0 1 0 6.4 M18 15c2 .7 3.3 2.2 3.5 4.5',
  ],
  [/product|catalog/i, 'M12 3 4 7v10l8 4 8-4V7z M4 7l8 4 8-4 M12 11v10'],
  [
    /service|support|call/i,
    'M4 14v-2a8 8 0 0 1 16 0v2 M4 13h3v6H5.500A1.5 1.5 0 0 1 4 17.500z M20 13h-3v6h1.500a1.5 1.5 0 0 0 1.5-1.500z',
  ],
  [/supply|stock|warehouse/i, DRAWN.boxes],
  [
    /logistic|deliver|ship/i,
    'M2.5 6h11v10h-11z M13.5 9.500h4l3.5 3.500v3h-7.5 M7 19a1.8 1.8 0 1 0 0-3.600A1.8 1.8 0 0 0 7 19z M17 19a1.8 1.8 0 1 0 0-3.6 1.8 1.8 0 0 0 0 3.600z',
  ],
  [/risk|audit|legal/i, 'M12 3v18 M7 21h10 M4 7h16 M4 7l-2 6a3 3 0 0 0 5 0z M20 7l-3 6a3 3 0 0 0 5 0z'],
  [
    /content|course/i,
    'M12 6.500C10 5 6.5 4.5 3 5v13.500c3.5-.5 7 0 9 1.5 2-1.5 5.5-2 9-1.500V5c-3.5-.5-7 0-9 1.500z M12 6.500V20',
  ],
  [/partner|vendor|shop|till/i, 'M4 10v10h16V10 M3 10l2-6h14l2 6z M9.5 20v-6h5v6'],
  [/engage|event|product use/i, 'M2.5 12h4l3 7.5 5-15 3 7.500h4'],
  [/feedback|review/i, 'M4 5h16v11H11l-4.5 4v-4H4z'],
];
/** The icon of a domain that has one. */
export const ownIcon = (domain: string) => DOMAINS.find(([word]) => word.test(domain))?.[1];
