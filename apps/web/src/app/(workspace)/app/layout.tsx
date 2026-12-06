"use client";

import { Suspense, useState, type ReactNode } from "react";
import { RequireAuth } from "@/components/RequireAuth";
import { Shell } from "@/components/shell/Shell";
import type { User } from "@/lib/auth";

// Mounts once and persists across /app/* navigations; the pages below are markers that name the active tab.
export default function WorkspaceLayout({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  return (
    <RequireAuth onUser={setUser}>
      {user && (
        <Suspense fallback={null}>
          <Shell key={user.id} userId={user.id} userName={user.display_name || user.email} />
        </Suspense>
      )}
      {children}
    </RequireAuth>
  );
}
