/**
 * A one-time secret carried by an emailed link. It travels in the URL fragment
 * (#token=…), which browsers never send to a server or as a referrer. Links sent before
 * that change carry ?token=…, which is still read. Either way the page holds it in memory
 * only and removes it from the address bar and history at once.
 */

export function readLinkToken(): string | null {
  const fragment = new URLSearchParams(window.location.hash.slice(1)).get("token");
  return fragment || new URLSearchParams(window.location.search).get("token") || null;
}

export function scrubLinkToken() {
  const { hash, search, pathname } = window.location;
  if (hash.includes("token=") || search.includes("token=")) {
    window.history.replaceState(null, "", pathname);
  }
}
