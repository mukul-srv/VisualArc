"use client";

import { Suspense, useState, type ReactNode } from "react";
import { RequireAuth } from "@/components/RequireAuth";
import { Shell } from "@/components/shell/Shell";

// Mounts once and persists across /app/* navigations; the pages below are markers that name the active tab.
export default function WorkspaceLayout({ children }: { children: ReactNode }) {
  const [userId, setUserId] = useState<string | null>(null);
  return (
    <RequireAuth onUser={(u) => setUserId(u.id)}>
      {userId && (
        <Suspense fallback={null}>
          <Shell key={userId} userId={userId} />
        </Suspense>
      )}
      {children}
    </RequireAuth>
  );
}
