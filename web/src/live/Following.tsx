import { LogIn, Radio, Unplug } from 'lucide-react';
import { useEffect, useState, type RefObject } from 'react';
import { ago } from '../panels/ago.ts';
import { Hint } from '../panels/Hint.tsx';
import { reading, said, type Live, type LiveFile } from './useLive.ts';

const since = (ms: number) => {
  const s = Math.max(0, Math.round(ms / 1000));
  return s < 100
    ? `${s} s ago`
    : s < 6000
      ? `${Math.round(s / 60)} min ago`
      : ago(new Date(Date.now() - ms).toISOString(), Date.now());
};
const clock = (at: string) => {
  const then = new Date(at);
  const day = Date.now() - then.getTime() < 20 * 3_600_000 ? {} : ({ weekday: 'short' } as const);
  return then.toLocaleString('en', { ...day, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
};

/** Says that the map follows the platform, and what went silent. */
export function Following({ live, last }: { live: Live; last: RefObject<LiveFile | null> }) {
  if (live.shut)
    return (
      <Hint tip="This canvas no longer opens for you. Sign in again to follow it">
        <button className="pill silent" aria-label="Signed out" onClick={() => location.reload()}>
          <LogIn size={18} />
          <span>Signed out</span>
        </button>
      </Hint>
    );
  const [worst] = live.silent;
  const Icon = worst && !reading(worst) ? Unplug : Radio;
  const words = worst && said(worst) + (worst.heard ? ` since ${clock(worst.heard)}` : '');
  return (
    <Hint tells tip={<Sources {...{ live, last }} />}>
      <button className={worst ? 'pill silent' : 'pill square'} aria-label={words ?? 'Follows the platform'}>
        <Icon size={18} />
        {words && <span>{words}</span>}
      </button>
    </Hint>
  );
}

function Sources({ live, last }: { live: Live; last: RefObject<LiveFile | null> }) {
  const [, look] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => look((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, []);
  const { sources = [] } = last.current ?? {};
  const own = live.silent.filter((s) => !sources.some((o) => o.name === s.name));
  return (
    <>
      <b>{live.silent.length ? 'Not everything is heard' : 'Follows the platform'}</b>
      {[...own, ...sources].map((s) => (
        <span className="heard" key={s.name}>
          {s.name}
          {s.heard && <small>{since(Date.now() - Date.parse(s.heard))}</small>}
          {reading(s) && <small>being read for the first time</small>}
          {s.problem && <em>{s.problem}</em>}
        </span>
      ))}
    </>
  );
}
