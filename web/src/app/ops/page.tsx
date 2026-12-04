import React, { Suspense } from "react";
import { OpsWorkspace } from "@/components/OpsWorkspace";

export default function OpsPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-7xl px-4 py-8 text-xs font-mono text-slate-500">
          Loading Operations Dashboard...
        </div>
      }
    >
      <OpsWorkspace />
    </Suspense>
  );
}
