/**
 * Serves the SYNTHETIC mock API on loopback for browser checks:
 *   pnpm mock-api
 *   $env:SCHOOL_ERP_API_ORIGIN = "http://127.0.0.1:8099"; pnpm dev
 * It has no authentication and must never be deployed.
 * Switch the synthetic persona with /api/v1/__mock?persona=superadmin|viewer|owner|signed_out
 */
import { createServer } from "node:http";

import { createData, handle } from "./mock-api.mjs";

const data = createData();
const port = Number(process.env.MOCK_API_PORT ?? 8099);

createServer(async (request, response) => {
  const url = new URL(request.url, "http://mock.test");
  if (url.pathname === "/api/v1/__mock") {
    data.persona = url.searchParams.get("persona") ?? data.persona;
    response.writeHead(200, { "Content-Type": "application/json" });
    return response.end(JSON.stringify({ persona: data.persona }));
  }
  let raw = "";
  for await (const chunk of request) raw += chunk;
  const { status, body } = handle(
    data,
    request.method,
    request.url,
    raw ? JSON.parse(raw) : undefined,
    request.headers,
  );
  response.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  response.end(JSON.stringify(body));
}).listen(port, "127.0.0.1", () => console.log(`SYNTHETIC mock API on http://127.0.0.1:${port}`));
