import { Hint } from '../panels/Hint.tsx';
import { iconOf, stateOf } from './Bar.tsx';
import type { Change } from './types.ts';
import { short, titleOf } from './words.ts';

const NAMED = 4;

/** The change that came right before something went wrong, the nearest one when there are more. */
export function Before({ changes, onChange }: { changes: Change[]; onChange: (id: string) => void }) {
  const [first] = changes;
  if (!first) return null;
  const Icon = iconOf(first);
  return (
    <Hint
      side="top"
      tip={
        <>
          <b>Changed since it last went well</b>
          {changes.slice(0, NAMED).map((c) => (
            <span key={c.id}>
              {short(c)} {titleOf(c)}
            </span>
          ))}
          {changes.length > NAMED && <span>and {changes.length - NAMED} more</span>}
          {changes.length === 1 && <span>{stateOf(first)}</span>}
          <small>Press to see all that {changes.length > 1 ? short(first) : 'it'} touches</small>
        </>
      }
    >
      <button className="before" onClick={() => onChange(first.id)}>
        <Icon size={16} />
        {short(first)}
        {changes.length > 1 && ` +${changes.length - 1}`}
      </button>
    </Hint>
  );
}
