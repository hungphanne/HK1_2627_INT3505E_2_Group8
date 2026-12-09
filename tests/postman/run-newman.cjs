const fs = require("node:fs");
const path = require("node:path");
const { parseArgs } = require("node:util");
const newman = require("newman");

const { values } = parseArgs({
  options: {
    "base-url": { type: "string" },
    report: { type: "string" },
  },
});
if (!values["base-url"]) {
  throw new Error("Pass --base-url pointing to the isolated Compose Gateway");
}
const gateway = new URL(values["base-url"]);
if (gateway.protocol !== "http:" || gateway.hostname !== "127.0.0.1" ||
    gateway.username || gateway.password || gateway.pathname !== "/" || gateway.search || gateway.hash) {
  throw new Error("Use a loopback HTTP Gateway origin, such as http://127.0.0.1:18374");
}
const report = values.report || path.join(__dirname, ".reports", `core-${Date.now()}.json`);
const collection = require("./hotelgenie-core.postman_collection.json");
const environment = require("./hotelgenie.postman_environment.json");
const plannedRequests = collection.item.reduce((count, folder) => count + folder.item.length, 0);

function paginationSize(response) {
  try {
    const size = response?.json()?.pagination?.per_page;
    return Number.isInteger(size) ? size : undefined;
  } catch {
    return undefined;
  }
}

newman.run({
  collection,
  environment,
  envVar: [{ key: "base_url", value: gateway.origin }],
  reporters: ["cli"],
  reporter: { cli: { noFailures: true } },
  timeout: 120_000,
  timeoutRequest: 8_000,
  timeoutScript: 5_000,
  ignoreRedirects: true,
}, (error, summary) => {
  if (error || !summary) {
    console.error("Newman could not complete the run.", error?.name || "No summary");
    process.exitCode = 1;
    return;
  }
  const { run } = summary;
  const skipped = run.executions.reduce((count, entry) =>
    count + (entry.assertions || []).filter((assertion) => assertion.skipped).length, 0);
  // Export only assertion names and response metadata, never bodies, headers or variable stores.
  const result = {
    collection: collection.info.name,
    elapsed_ms: run.timings.completed - run.timings.started,
    planned_requests: plannedRequests,
    requests: run.stats.requests,
    assertions: { ...run.stats.assertions, skipped },
    executions: run.executions.map(({ item, response }) => ({
      request: item.name,
      status: response?.code ?? null,
      content_type: response?.headers.one("Content-Type")?.value ?? null,
      pagination_per_page: paginationSize(response),
    })),
    failures: run.failures.map(({ source, error: failure }) => ({
      request: source?.name ?? null,
      check: failure?.test ?? null,
      kind: failure?.name ?? null,
    })),
  };
  fs.mkdirSync(path.dirname(report), { recursive: true });
  fs.writeFileSync(report, `${JSON.stringify(result, null, 2)}\n`);
  console.log(`JSON report: ${report}`);
  for (const failure of result.failures) {
    console.error(`${failure.request || "Run"}: ${failure.check || failure.kind || "Failed"}`);
  }
  if (run.failures.length || skipped || run.stats.requests.total !== plannedRequests) process.exitCode = 1;
});
