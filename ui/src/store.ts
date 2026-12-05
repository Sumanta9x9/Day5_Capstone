import { useSyncExternalStore } from 'react';
import type { QueryResponse, Tenant } from './types';

interface S { dark: boolean; tenant: Tenant; lastQuery?: QueryResponse; lastQueryText?: string }
let s: S = { dark: JSON.parse(localStorage.getItem('hgr.dark') ?? 'false'), tenant: (localStorage.getItem('hgr.tenant') as Tenant) || 'hospital_alpha' };
const ls = new Set<() => void>();
export const setStore = (p: Partial<S>) => { s = { ...s, ...p }; if (p.tenant) localStorage.setItem('hgr.tenant', p.tenant); ls.forEach((l) => l()); };
export const useStore = () => useSyncExternalStore((cb) => { ls.add(cb); return () => ls.delete(cb); }, () => s);
