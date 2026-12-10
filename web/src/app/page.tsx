import { AppShell, BrandLogo, CardLink } from "@/design-system";

/** The public home page. It makes no API or session calls. */
export default function Home() {
  return (
    <AppShell>
      <div className="mx-auto max-w-2xl space-y-8 py-4 sm:py-10">
        <div className="flex flex-col items-center text-center">
          <h1>
            <BrandLogo priority className="w-48 sm:w-60" />
          </h1>
          <p className="-mt-2 max-w-xl text-sm leading-6 text-secondary">
            Administration for standalone schools and educational trusts. Choose a module to
            continue.
          </p>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <CardLink href="/trusts" title="Trust Management">
            Trusts, administrators, staff, roles and permissions.
          </CardLink>
        </div>
      </div>
    </AppShell>
  );
}
