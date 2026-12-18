// Keep TAP output and exit status. Public check annotations contain only source
// locations and error types, never assertion values, media URLs or HTTP bodies.
import { basename } from "node:path";
import { tap } from "node:test/reporters";

async function* annotate(events) {
  for await (const event of events) {
    if (event.type === "test:fail") {
      const { file, line, details } = event.data;
      const error = details.error?.cause ?? details.error;
      const trace = error?.stack ?? "";
      const frame = trace.match(/\/tests\/([\w-]+(?:\.test)?\.mjs):(\d+):\d+/);
      const name = frame?.[1] ?? basename(file ?? "");
      const at = Number(frame?.[2] ?? line ?? 1);
      const kind = /^[\w.]+$/.test(error?.name ?? "")
        ? error.name
        : "TestFailure";
      if (/^[\w-]+(?:\.test)?\.mjs$/.test(name) && Number.isInteger(at)) {
        process.stdout.write(
          `::error file=frontend/tests/${name},line=${at}::${kind} in ${name}:${at}\n`,
        );
      }
    }
    yield event;
  }
}

export default async function* report(events) {
  yield* tap(annotate(events));
}
