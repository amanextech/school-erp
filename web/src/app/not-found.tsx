import Link from "next/link";

import { AppShell, Panel, linkClass } from "@/design-system";

export default function NotFound() {
  return (
    <AppShell>
      <div className="mx-auto max-w-xl">
        <Panel title="Page not found">
          <p>There is nothing at this address.</p>
          <Link href="/" className={linkClass}>
            Go to the home page
          </Link>
        </Panel>
      </div>
    </AppShell>
  );
}
