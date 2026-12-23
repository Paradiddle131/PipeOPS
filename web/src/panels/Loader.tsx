import { ArrowDownToLine, Check, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { copy } from '../again/copy.ts';
import type { Suggested, Tile, View } from '../graph/types.ts';
import { Hint } from './Hint.tsx';

const WHY: Record<Suggested['why'], string> = {
  time: 'It was busy each time rows arrived',
  name: 'It has the same name',
  order: 'It is the only loading task before dbt',
};
/** How long it says that the line was copied. */
const SAID = 2000;

/** The line for pipeops.yml, with every table here that the task probably fills. */
export function lineFor({ task }: Suggested, all: View): string {
  const fills = all.tiles.filter((t) => t.node?.loader?.task === task).map((t) => t.key);
  return `  - {task: "${task}", writes: [${fills.join(', ')}]}`;
}

/** Nothing says which task fills this table. Offers the setting that would, as a guess is no fact. */
export function Loader({ tile, all }: { tile: Tile; all: View }) {
  const [copied, setCopied] = useState<boolean | null>(null);
  useEffect(() => {
    if (copied === null) return;
    const timer = setTimeout(() => setCopied(null), SAID);
    return () => clearTimeout(timer);
  }, [copied]);
  const loader = tile.node!.loader!;
  const line = lineFor(loader, all);
  const Icon = copied === null ? ArrowDownToLine : copied ? Check : X;
  return (
    <Hint
      side="top"
      tip={
        <>
          <b>Probably loaded by {loader.task}</b>
          <span>{WHY[loader.why]}, but nothing says so</span>
          <span>If that is right, add this under jobs: in pipeops.yml</span>
          <code>{line.trim()}</code>
          <small>Press to copy</small>
        </>
      }
    >
      <button onClick={() => void copy(line).then(setCopied)}>
        <Icon size={16} />
        {copied === null ? 'Name its loader' : copied ? 'Copied for pipeops.yml' : 'Not allowed here'}
      </button>
    </Hint>
  );
}
