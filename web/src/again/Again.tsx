import {
  ArrowDown,
  CalendarPlus,
  CalendarX2,
  Check,
  Copy,
  Inbox,
  ListRestart,
  RotateCcw,
  Timer,
  X,
} from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Hint } from '../panels/Hint.tsx';
import { STATUS_ICON } from '../panels/icons.ts';
import { plural } from '../panels/Tips.tsx';
import type { Problem, Run } from '../trace/types.ts';
import { fewOf, lasting, wentWrong } from '../trace/words.ts';
import { copy } from './copy.ts';
import { command, doing, periodsOf } from './plans.ts';
import type { Plan, Redo } from './types.ts';

const ICON = { again: RotateCcw, fill: CalendarPlus, send: Inbox, wait: Timer };
const FIRST = { fix: 'Fix that first', answer: 'Wait until it does' };
const NAMED = 3;
/** How long a copied step says so. */
const SAID = 2000;

interface Props {
  plan: Plan;
  problems: ReadonlyMap<string, Problem>;
  runs: Run[];
  nameOf: (node: string) => string;
  /** Steps shown before the rest folds away. */
  most: number;
  /** How much of the screen it takes, which changes with its rows. */
  onHigh: (pixels: number) => void;
  onProblem: (problem: Problem) => void;
  onClose: () => void;
}

/** What to run again and in which order, at the lower edge of the screen. Somebody else runs it. */
export function Again({ plan, problems, runs, nameOf, most, onHigh, onProblem, onClose }: Props) {
  const { steps, first } = plan;
  const [all, setAll] = useState(false);
  /** What was copied last, and whether that worked. */
  const [copied, setCopied] = useState<{ step: number; done: boolean } | null>(null);
  const timer = useRef(0);
  useEffect(() => () => clearTimeout(timer.current), []);
  const take = async (step: number, text: string) => {
    setCopied({ step, done: await copy(text) });
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setCopied(null), SAID);
  };
  const sized = useCallback((el: HTMLElement) => {
    const seen = new ResizeObserver(() => onHigh(el.offsetHeight));
    seen.observe(el);
    return () => seen.disconnect();
  }, []);
  const shown = all || steps.length <= most ? steps : steps.slice(0, most - 1);
  const Failed = STATUS_ICON.failed;
  const wrong = plan.for.flatMap(({ problem }) => problems.get(problem ?? '') ?? []);
  const lacking = plan.for.flatMap(({ gap }) => gap ?? []);
  const thin = plan.for.flatMap(({ rows }) => (rows ? nameOf(rows) : []));
  const cut = plan.for.some((what) => what.cut);
  return (
    <section className="strip again" aria-label="What to run again" ref={sized}>
      <header>
        <div>
          {wrong.map((problem) => (
            <Hint
              key={problem.id}
              side="top"
              tip={
                <>
                  <b>{wentWrong(problem)}</b>
                  <span>{lasting(problem)}</span>
                  <small>Press to go to where it went wrong</small>
                </>
              }
            >
              <button className="wrong" onClick={() => onProblem(problem)}>
                <Failed size={15} />
                <span>
                  {wentWrong(problem)}
                  {first && <em>. {FIRST[first]}</em>}
                </span>
              </button>
            </Hint>
          ))}
          {!wrong.length && !!lacking.length && (
            <p>
              <CalendarX2 size={15} />
              <span>Fills what {lacking.join(' and ')} left out</span>
            </p>
          )}
          {!wrong.length && !lacking.length && (
            <p>
              <ArrowDown size={15} />
              <span>
                {cut
                  ? `Builds ${fewOf(thin)} again with all rows`
                  : first
                    ? `${thin.join(' and ')} got too few rows`
                    : `Brings in the rows that ${thin.join(' and ')} got later`}
                {first && <em>. {FIRST[first]}</em>}
              </span>
            </p>
          )}
        </div>
        <Hint side="top" tip="Back to the whole map (Esc)">
          <button className="step" aria-label="Close these steps" onClick={onClose}>
            <X size={20} />
          </button>
        </Hint>
      </header>
      <ol>
        {shown.map((step, i) => (
          <li key={i}>
            <Step
              {...{ step, number: i + 1, runs, nameOf }}
              copied={copied?.step === i ? copied.done : null}
              onCopy={() => void take(i, command(step))}
            />
          </li>
        ))}
        {shown.length < steps.length && (
          <li>
            <button className="redo more" onClick={() => setAll(true)}>
              +{steps.length - shown.length} more
            </button>
          </li>
        )}
      </ol>
    </section>
  );
}

interface StepProps {
  step: Redo;
  number: number;
  runs: Run[];
  nameOf: (node: string) => string;
  copied: boolean | null;
  onCopy: () => void;
}
function Step({ step, number, runs, nameOf, copied, onCopy }: StepProps) {
  const { pipeline, how, from = [], tables = [], sent = [], incremental = [], commands = [] } = step;
  const Icon = ICON[how];
  const reasons = runs.filter((r) => r.cause && step.runs?.includes(r.id)).map((r) => r.cause!.text);
  const said = [...new Set(reasons)];
  const names = (nodes: string[]) =>
    nodes.slice(0, NAMED).map(nameOf).join(', ') +
    (nodes.length > NAMED ? ` and ${nodes.length - NAMED} more` : '');
  const about = (
    <>
      <i>{number}</i>
      <span>
        <b>{pipeline}</b>
        <span>
          <Icon size={13} />
          {copied === null
            ? periodsOf(step) || (how === 'send' ? 'needs its file' : 'last run')
            : copied
              ? 'Copied'
              : 'Not allowed here'}
        </span>
      </span>
    </>
  );
  return (
    <Hint
      side="top"
      tells={!commands.length}
      tip={
        <>
          <b>{doing(step)}</b>
          {number > 1 && <span>Once step {number - 1} is done</span>}
          {how === 'again' && from.length > 0 && <span>From {from.join(', ')} on</span>}
          {said.slice(0, 2).map((text) => (
            <span key={text}>It failed: {text}</span>
          ))}
          {tables.length > 0 && <span>Writes {plural(tables.length, 'table')}</span>}
          {sent.length > 0 && <span>Sends {names(sent)} once more. Whoever gets it has it already</span>}
          {incremental.length > 0 && (
            <span>{names(incremental)} may only look at new rows. Check that these days are in it</span>
          )}
          {commands.map((c) => (
            <code key={c}>{c.replaceAll(' --', '\n  --')}</code>
          ))}
          {commands.length > 0 && <small>Press to copy</small>}
        </>
      }
    >
      {commands.length ? (
        <button className="redo" onClick={onCopy}>
          {about}
          {copied ? <Check size={16} /> : <Copy size={16} />}
        </button>
      ) : (
        <span className="redo" tabIndex={0}>
          {about}
        </span>
      )}
    </Hint>
  );
}

/** Opens the steps, from a card or beside a problem. */
export function ToPlan({ plan, onPlan }: { plan: Plan; onPlan: (plan: Plan) => void }) {
  const { steps } = plan;
  return (
    <Hint
      side="top"
      tip={
        <>
          <b>What to run again, in order</b>
          {steps.slice(0, NAMED + 1).map((s, i) => (
            <span key={i}>
              {i + 1}. {doing(s)}
            </span>
          ))}
          {steps.length > NAMED + 1 && <span>and {steps.length - NAMED - 1} more</span>}
          <small>Press for the commands</small>
        </>
      }
    >
      <button onClick={() => onPlan(plan)}>
        <ListRestart size={16} />
        Run again
      </button>
    </Hint>
  );
}
