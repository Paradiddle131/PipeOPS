import { useEffect, useMemo, useState } from 'react';
import { load, type Live } from '../live/useLive.ts';
import type { Asked, ColumnsFile, ValueFile } from './types.ts';
import { askAt } from './useNumbers.ts';

interface Files {
  id: string;
  /** What its columns are made of, and single numbers that were followed, are in the folder next to it. */
  columns?: true;
  values?: true;
  /** Somebody runs PipeOPS behind this page, and it can look things up in the warehouse. */
  ask?: true;
}
const NONE: Asked[] = [];

/** One file, once it is wanted. Null until it is there, and after it could not be read. */
function useFile<T>(path: string | null, version?: string): T | null {
  const [file, setFile] = useState<{ path: string; content: T } | null>(null);
  useEffect(() => {
    if (path) return load<T>(path, version, (content) => setFile(content && { path, content }));
  }, [path, version]);
  return file && file.path === path ? file.content : null;
}

/** The numbers someone followed, and what the open column or number is made of. */
export function useColumns(
  source: Files | undefined,
  column: string | null,
  value: string | null,
  live: Live | null,
) {
  const folder = source && `./graphs/${encodeURIComponent(source.id)}`;
  const list = useFile<{ generated_at: string; values: Asked[] }>(
    source?.values ? `${folder}/values.json` : null,
    live?.files.values,
  );
  const columns = useFile<ColumnsFile>(
    source?.columns && (column || value) ? `${folder}/columns.json` : null,
    live?.files.columns,
  );
  const [own, setOwn] = useState<{ of: string; asked: Asked }[]>([]);
  /** What was asked for here comes first, until the list has it too, or no longer has it. */
  const asked = useMemo(() => {
    const [listed, since] = [list?.values ?? NONE, list?.generated_at ?? ''];
    const fresh = own.filter((o) => o.of === source?.id && o.asked.at > since).map((o) => o.asked);
    return fresh.length ? [...fresh, ...listed.filter((a) => fresh.every((f) => f.id !== a.id))] : listed;
  }, [list, own, source?.id]);
  const number = useFile<ValueFile>(
    source?.values && value ? `${folder}/values/${encodeURIComponent(value)}.json` : null,
    live || source?.ask ? asked.find((a) => a.id === value)?.at : undefined,
  );
  const ask = useMemo(() => (source?.ask ? askAt(source.id) : null), [source]);
  const add = (asked: Asked) =>
    setOwn((was) => [{ of: source!.id, asked }, ...was.filter((o) => o.asked.id !== asked.id)]);
  return { asked, columns, number, ask, add };
}
