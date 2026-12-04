import React from "react";
import Link from "next/link";
import { Activity, Compass, Flame, Home, Server } from "lucide-react";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-2xl px-4 py-20 text-center space-y-5">
      <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl border border-emerald-200 dark:border-emerald-800/60 bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-400">
        <Compass className="h-7 w-7" aria-hidden="true" />
      </div>
      <div className="space-y-1.5">
        <div className="font-mono text-xs font-bold uppercase tracking-widest text-emerald-700 dark:text-emerald-400">
          HTTP 404 · Unknown Mesh Route
        </div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-100">
          Route Not Found in Kolapata Pay Console
        </h1>
        <p className="text-sm text-slate-600 dark:text-slate-400 max-w-md mx-auto">
          Unknown routes and identifiers are never coerced. Return to one of the verified operator views below.
        </p>
      </div>
      <div className="flex flex-wrap items-center justify-center gap-2.5 pt-2">
        <Link
          href="/ops"
          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-800"
        >
          <Activity className="h-3.5 w-3.5" aria-hidden="true" />
          Operations Dashboard (/ops)
        </Link>
        <Link
          href="/simulate"
          className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/40 px-4 py-2 text-xs font-semibold text-amber-900 dark:text-amber-200 hover:bg-amber-100 dark:hover:bg-amber-900/50"
        >
          <Flame className="h-3.5 w-3.5" aria-hidden="true" />
          Fault Injection (/simulate)
        </Link>
        <Link
          href="/admin"
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-4 py-2 text-xs font-semibold text-slate-800 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
        >
          <Server className="h-3.5 w-3.5" aria-hidden="true" />
          Admin &amp; Alerts (/admin)
        </Link>
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-4 py-2 text-xs font-semibold text-slate-800 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
        >
          <Home className="h-3.5 w-3.5" aria-hidden="true" />
          Overview (/)
        </Link>
      </div>
    </div>
  );
}
