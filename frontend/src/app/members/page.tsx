"use client";

import AuthenticatedLayout from "../(authenticated)/layout";

export default function MembersPage() {
  return (
    <AuthenticatedLayout>
      <main className="mx-auto max-w-4xl p-8">
        <h1 className="text-2xl font-semibold">Members</h1>
        <p className="mt-4 text-gray-600">Membership administration shell.</p>
      </main>
    </AuthenticatedLayout>
  );
}
