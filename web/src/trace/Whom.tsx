import { User, UserRoundX } from 'lucide-react';
import { TileIcon } from '../panels/TileIcon.tsx';
import { plural } from '../panels/Tips.tsx';
import type { Whom as Found } from './whom.ts';

const NAMED = 5;

/** Which dashboards and files rest on it, and who owns what is hit. */
export const Whom = ({ ends, owners }: Found) => (
  <>
    {ends.slice(0, NAMED).map((t) => (
      <span className="state" key={t.key}>
        <TileIcon tile={t} size={20} />
        {t.name}
      </span>
    ))}
    {ends.length > NAMED && <span>and {plural(ends.length - NAMED, 'more', 'more')}</span>}
    {owners.slice(0, NAMED).map(([name, count]) => (
      <span className="state" key={name}>
        {name ? <User size={16} /> : <UserRoundX size={16} />}
        {name ?? 'No owner known'}, {count}
      </span>
    ))}
    {owners.length > NAMED && <span>and {plural(owners.length - NAMED, 'more owner')}</span>}
  </>
);
