"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { bootstrapRefresh, clearMemorySession, fetchMe } from "@/lib/auth/session";

export default function AuthenticatedLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const session = await bootstrapRefresh();
        if (!session?.accessToken) {
          clearMemorySession();
          router.replace("/login");
          return;
        }
        await fetchMe(session.accessToken);
        if (!cancelled) setReady(true);
      } catch {
        clearMemorySession();
        if (!cancelled) {
          setError("Unable to reach authentication service.");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [router]);

  if (error) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <p>{error}</p>
      </div>
    );
  }
  if (!ready) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <p>Loading session…</p>
      </div>
    );
  }
  return <>{children}</>;
}
