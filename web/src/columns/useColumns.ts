import { useEffect, useState } from 'react';
import { load, type Live } from '../live/useLive.ts';
import type { Asked, ColumnsFile, ValueFile } from './types.ts';

interface Files {
  id: string;
  /** What its columns are made of, and single numbers that were followed, are in the folder next to it. */
  columns?: true;
  values?: true;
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
  const list = useFile<{ values: Asked[] }>(
    source?.values ? `${folder}/values.json` : null,
    live?.files.values,
  );
  const columns = useFile<ColumnsFile>(
    source?.columns && column ? `${folder}/columns.json` : null,
    live?.files.columns,
  );
  const number = useFile<ValueFile>(
    source?.values && value ? `${folder}/values/${encodeURIComponent(value)}.json` : null,
  );
  return { asked: list?.values ?? NONE, columns, number };
}
