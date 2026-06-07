"use client";

import Link from "next/link";
import AuthenticatedLayout from "../(authenticated)/layout";

export default function DashboardPage() {
  return (
    <AuthenticatedLayout>
      <main className="mx-auto max-w-4xl p-8">
        <h1 className="mb-4 text-2xl font-semibold">Operations Dashboard</h1>
        <nav className="flex gap-4 text-sm">
          <Link href="/organization">Organization</Link>
          <Link href="/members">Members</Link>
        </nav>
        <p className="mt-6 text-gray-600">Pickup operations portal shell (Phase 02).</p>
      </main>
    </AuthenticatedLayout>
  );
}
