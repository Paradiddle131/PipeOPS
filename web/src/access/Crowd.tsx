import { Download, KeyRound, LockOpen, UserRound, Users, X } from 'lucide-react';
import { useState } from 'react';
import { HUE } from '../canvas/look.ts';
import { capital } from '../graph/filter.ts';
import type { Tile } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { TableName } from '../panels/Tips.tsx';
import { fewOf } from '../trace/words.ts';
import type { Crowd as Everyone, Did, Mark } from './crowd.ts';
import { initials, MayLines, Reading } from './Guard.tsx';
import type { AccessFile } from './types.ts';

/** Tables on show before the rest folds away. */
const MOST = 14;
/** What one person takes of the width, and the names of the tables at least. */
const [WIDE, NAMES] = [32, 140];
/** How wide it is best, and more than that leaves too little of the map. */
export const widthFor = (people: number) => Math.min(460, 40 + NAMES + WIDE * (people + 1));
const SAID: Record<Did, string> = {
  took: 'saw it and saved it',
  saw: 'saw it',
  may: 'may, but never did',
  unsure: 'may, if its policy tag lets them',
  refused: 'was refused',
};

interface Props {
  crowd: Everyone;
  /** About tables that are open to more people than their label says, not about personal columns. */
  loose: boolean;
  access: AccessFile;
  room: number;
  onTable: (key: string) => void;
  onReader: (who: string) => void;
  onClose: () => void;
}

/** Who saw what, and who else may: tables down, people across. */
export function Crowd({ crowd, loose, access, room, onTable, onReader, onClose }: Props) {
  const { people, rows, everything } = crowd;
  const [all, setAll] = useState(false);
  const [everyone, setEveryone] = useState(false);
  const fits = Math.max(3, Math.floor((room - NAMES) / WIDE) - 1);
  const across = everyone || people.length <= fits + 1 ? people : people.slice(0, fits);
  const down = all || rows.length <= MOST + 1 ? rows : rows.slice(0, MOST);
  const saw = people.filter((p) => p.saw).length;
  const { rights, since } = access;
  const more = people.length - saw;
  const said = [
    since ? `${saw || 'nobody'} ${loose ? 'read' : 'saw'} it` : 'not known who did',
    rights ? `${more} ${since ? 'more ' : ''}may` : 'not known who may',
  ];
  return (
    <>
      <div className="head">
        <span className="emblem">{loose ? <LockOpen size={26} /> : <UserRound size={26} />}</span>
        <div>
          <h2>{loose ? 'Open to more than its label' : 'Personal data'}</h2>
          <Hint
            side="left"
            tells
            tip={
              <>
                {since && <span>By the queries since {since.slice(0, 10)}</span>}
                {rights && <span>By the rights of {rights.asked_at.slice(0, 10)}</span>}
                {rights?.lacks && <span>Not known: {fewOf(rights.lacks, 5)}</span>}
                {everything.length > 0 && <span>May read every table: {fewOf(everything, 5)}</span>}
              </>
            }
          >
            <p tabIndex={0}>
              {capital(said.join(', '))}
              {rights?.lacks && ' or more'}
            </p>
          </Hint>
        </div>
        <button className="close" onClick={onClose} aria-label="Close">
          <X size={20} />
        </button>
      </div>
      {people.length > 0 && (
        <div className="body crowd">
          <table>
            <thead>
              <tr>
                <td />
                {across.map(({ who, group, saw, may }) => (
                  <th key={who} scope="col">
                    <Hint
                      side="top"
                      tip={
                        <>
                          <b>{who}</b>
                          {group && <span>A group. Who is in it is not known</span>}
                          <span>
                            Saw {saw} of these, {may} more open
                          </span>
                          {saw > 0 && <small>Press for everything they read</small>}
                        </>
                      }
                    >
                      <button
                        className={saw ? 'saw' : ''}
                        aria-disabled={!saw}
                        onClick={() => saw && onReader(who)}
                      >
                        <span className="unseen">{who}</span>
                        {group ? <Users size={15} /> : <span aria-hidden="true">{initials(who)}</span>}
                      </button>
                    </Hint>
                  </th>
                ))}
                {across.length < people.length && (
                  <th>
                    <button
                      aria-label={`Show ${people.length - across.length} more people`}
                      onClick={() => setEveryone(true)}
                    >
                      +{people.length - across.length}
                    </button>
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {down.map(({ tile, marks }) => (
                <tr key={tile.key}>
                  <th scope="row">
                    <button onClick={() => onTable(tile.key)} title={tile.name}>
                      <i style={{ background: HUE[tile.stage] }} />
                      <span>
                        <TableName of={tile} />
                      </span>
                    </button>
                  </th>
                  {across.map(({ who }) => {
                    const mark = marks.get(who);
                    return <td key={who}>{mark && <Cell {...{ who, tile, mark, rights }} />}</td>;
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          {down.length < rows.length && (
            <button className="more" onClick={() => setAll(true)}>
              +{rows.length - down.length} more tables
            </button>
          )}
          <p className="key" aria-hidden="true">
            <i className="did saw" /> {loose ? 'read' : 'saw'}
            <i className="did took">
              <Download size={11} />
            </i>
            saved
            <i className="did may" /> may
          </p>
        </div>
      )}
    </>
  );
}

interface CellProps {
  who: string;
  tile: Tile;
  mark: Mark;
  rights: AccessFile['rights'];
}

function Cell({ who, tile, mark: { did, read, may }, rights }: CellProps) {
  return (
    <Hint
      side="top"
      tells
      tip={
        <>
          {read ? <Reading {...read} /> : <b>{who}</b>}
          <span className="state">
            <KeyRound size={14} />
            {tile.name}
          </span>
          {may ? (
            <MayLines may={may} since={read ? undefined : tile.access?.since} />
          ) : (
            rights && <span>{rights.lacks ? 'Not known by what right' : 'May not read it now'}</span>
          )}
        </>
      }
    >
      <span className={`did ${did}`} role="img" tabIndex={-1} aria-label={`${who} ${SAID[did]}`}>
        {did === 'took' && <Download size={11} />}
        {did === 'refused' && <X size={13} />}
      </span>
    </Hint>
  );
}
