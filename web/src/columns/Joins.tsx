import { ChevronDown, Combine, Link2 } from 'lucide-react';
import { useState } from 'react';
import type { Joined, Tile, View } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { Name, plural, TableName } from '../panels/Tips.tsx';

const FEW = 8;

/** The columns that are the same in both tables, once where they have the same name. */
const same = (join: Joined, between = ', ') =>
  join.on.map(([mine, theirs]) => (mine === theirs ? mine : `${mine} = ${theirs}`)).join(between);

interface Props {
  tile: Tile;
  all: View;
  onStep: (key: string) => void;
}

/** The tables that belong with this one, row by row, in one line that unfolds. */
export function Joins({ tile, all, onStep }: Props) {
  const [open, setOpen] = useState(false);
  const [more, setMore] = useState(false);
  const joins = tile.node!.joins ?? [];
  if (!joins.length) return null;
  const nameOf = (join: Joined) => all.tiles[all.byKey.get(join.to)!]?.name ?? join.to;
  const names = [...new Set(joins.map(nameOf))];
  const shown = more || joins.length <= FEW + 1 ? joins : joins.slice(0, FEW);
  return (
    <div className="joins">
      <Hint
        side="left"
        tip={
          open ? (
            'Fold it away'
          ) : (
            <>
              <b>Joins {plural(names.length, 'table')}</b>
              <small>Press for the columns</small>
            </>
          )
        }
      >
        <button className="opens" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span>{open ? 'Joins' : `Joins ${names.join(', ')}`}</span>
          <small>
            <Combine size={15} role="img" aria-label="Tables it joins" />
            {names.length}
          </small>
          <ChevronDown size={16} />
        </button>
      </Hint>
      {open && (
        <ul className="entries">
          {shown.map((join) => {
            const other = all.tiles[all.byKey.get(join.to)!];
            return (
              <li key={join.to + same(join)}>
                <Hint side="left" tip={<Told {...{ join }} name={nameOf(join)} />}>
                  <button onClick={() => onStep(join.to)}>
                    <span>
                      {other ? <TableName of={other} /> : <Name>{join.to}</Name>}
                      <small>
                        <Name>{same(join)}</Name>
                        {join.more && ' and more'}
                      </small>
                    </span>
                    {join.declared && <Link2 size={14} aria-label="Declared in dbt" role="img" />}
                  </button>
                </Hint>
              </li>
            );
          })}
          {joins.length > shown.length && (
            <li>
              <button className="rest" onClick={() => setMore(true)}>
                +{joins.length - shown.length} more
              </button>
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

function Told({ join, name }: { join: Joined; name: string }) {
  const seen = join.used && `in the SQL of ${plural(join.used, 'table')}`;
  return (
    <>
      <b>{name}</b>
      <code>{same(join, ' and ')}</code>
      {join.more && <span>With more conditions than that</span>}
      <span>
        {join.declared ? `Declared in dbt${seen ? `, and ${seen}` : ''}` : `Not declared, only seen ${seen}`}
      </span>
      <small>Press to go to it</small>
    </>
  );
}
