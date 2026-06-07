"use client";

import AuthenticatedLayout from "../(authenticated)/layout";

export default function OrganizationPage() {
  return (
    <AuthenticatedLayout>
      <main className="mx-auto max-w-4xl p-8">
        <h1 className="text-2xl font-semibold">Organization Settings</h1>
        <p className="mt-4 text-gray-600">Organization profile administration shell.</p>
      </main>
    </AuthenticatedLayout>
  );
}
