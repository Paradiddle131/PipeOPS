import { GitPullRequest } from 'lucide-react';
import { Hint } from '../panels/Hint.tsx';
import { plural } from '../panels/Tips.tsx';
import type { Change } from './types.ts';
import { short, titleOf } from './words.ts';

const NAMED = 4;

interface Props {
  /** Open pull requests that touch something here, and whether one is on show. */
  open: Change[];
  shown: boolean;
  onShow: (id: string | null) => void;
}

/** How many pull requests wait to change something here. */
export const Waiting = ({ open, shown, onShow }: Props) => (
  <Hint
    tip={
      <>
        <b>{plural(open.length, 'open pull request')}</b>
        {open.slice(0, NAMED).map((c) => (
          <span key={c.id}>
            {short(c)} {titleOf(c)}
          </span>
        ))}
        {open.length > NAMED && <span>and {open.length - NAMED} more</span>}
        <small>{shown ? 'Press to show everything' : 'Press to see what they would change'}</small>
      </>
    }
  >
    <button
      className="pill waiting"
      aria-pressed={shown}
      aria-label={plural(open.length, 'open pull request')}
      onClick={() => onShow(shown ? null : open[0].id)}
    >
      <GitPullRequest size={17} />
      {open.length}
    </button>
  </Hint>
);
