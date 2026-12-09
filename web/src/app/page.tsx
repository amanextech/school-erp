import { AppShell, CardLink, PageHeader } from "@/design-system";

/** The public home page. It makes no API or session calls. */
export default function Home() {
  return (
    <AppShell>
      <div className="mx-auto max-w-2xl space-y-8 py-4 sm:py-10">
        <PageHeader
          accent
          title="School Management ERP"
          description="Administration for standalone schools and educational trusts. Choose a module to continue."
        />
        <div className="grid gap-3 sm:grid-cols-2">
          <CardLink href="/trusts" title="Trust Management">
            Trusts, administrators, staff, roles and permissions.
          </CardLink>
        </div>
      </div>
    </AppShell>
  );
}
