import { useCallback, useEffect, useRef, useState } from 'react';

export interface Async<T> { data?: T; error?: Error; loading: boolean; reload: () => void }

/** Fetch + optional polling. Keeps last good data on refresh errors. */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = [], pollMs?: number): Async<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<Error>();
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const run = useCallback((silent: boolean) => {
    if (!silent) setLoading(true);
    return fnRef.current().then((d) => { setData(d); setError(undefined); }, (e: Error) => setError(e)).finally(() => setLoading(false));
  }, []);
  useEffect(() => {
    let live = true;
    const go = (s: boolean) => { if (live) void run(s); };
    go(false);
    const id = pollMs ? window.setInterval(() => !document.hidden && go(true), pollMs) : undefined;
    return () => { live = false; if (id) clearInterval(id); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, pollMs]);
  return { data, error, loading: loading && !data, reload: () => void run(true) };
}

export function useHashRoute(defaultRoute: string): [string, (r: string) => void] {
  const get = () => window.location.hash.replace(/^#\/?/, '') || defaultRoute;
  const [r, setR] = useState(get);
  useEffect(() => { const h = () => setR(get()); window.addEventListener('hashchange', h); return () => window.removeEventListener('hashchange', h); }, []);
  return [r, (n) => { window.location.hash = `/${n}`; }];
}

export function useLocal<T>(key: string, init: T): [T, (v: T) => void] {
  const [v, setV] = useState<T>(() => { try { const s = localStorage.getItem(key); return s ? (JSON.parse(s) as T) : init; } catch { return init; } });
  return [v, (n) => { setV(n); try { localStorage.setItem(key, JSON.stringify(n)); } catch { /* ignore */ } }];
}
