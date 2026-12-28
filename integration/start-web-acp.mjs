import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { pathToFileURL } from "node:url";

// The pinned npm build supplies the unmodified Web bundle and Host dependencies.
// Resolve the one locally modified Host plugin to its version-matched source.
const [binary, ...args] = process.argv.slice(2);
if (!binary) throw new Error("The installed DSH executable path is required.");
const entry = pathToFileURL(binary);
const manifest = JSON.parse(readFileSync(new URL("../package.json", entry), "utf8"));
if (manifest.version !== "0.2.2-rc.5") {
  throw new Error("The combined Host requires the version-matched DSH 0.2.2-rc.5 runtime.");
}
const overlays = [
  ["dsh-acp", "../packages/acp/acp/src/"],
  ["dsh-agent", "../packages/core/agent/src/"],
  ["dsh-agent-loop", "../packages/core/agent-loop/src/"],
].map(([name, source]) => ({
  module: new URL(`../node_modules/@deepseek-ai/${name}/lib/index.js`, entry),
  source: new URL(source, import.meta.url),
}));
// The npm runtime inlines Cordis's const enum during its TypeScript build.
// Node transforms individual source files and needs the same inlining here.
const fiberStates = readFileSync(new URL("../vendor/cordis/src/fiber.ts", import.meta.url), "utf8")
  .match(/export const enum FiberState \{([^}]+)\}/)[1].match(/[A-Z_]+/g);

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "dsh-local-web-session-refresh") {
      return nextResolve(new URL("./web-session-refresh/host.mjs", import.meta.url).href, context);
    }
    const fromSource = overlays.find(({ source }) => context.parentURL?.startsWith(source.href));
    const fromPackage = fromSource && !specifier.startsWith(".") && !specifier.startsWith("node:");
    const result = nextResolve(specifier, fromPackage ? { ...context, parentURL: fromSource.module.href } : context);
    const replacement = overlays.find(({ module }) => module.href === result.url);
    return replacement ? nextResolve(new URL("index.ts", replacement.source).href, context) : result;
  },
  load(url, context, nextLoad) {
    const result = nextLoad(url, context);
    if (!overlays.some(({ source }) => url === new URL("index.ts", source).href)) return result;
    const source = readFileSync(new URL(url), "utf8");
    if (!source.includes(", FiberState,")) return result;
    return { ...result, source: source.replace(", FiberState,", ",")
      .replace(/FiberState\.([A-Z_]+)/g, (_, name) => {
        const value = fiberStates.indexOf(name);
        if (value === -1) throw new Error(`Unsupported Cordis FiberState: ${name}`);
        return String(value);
      }) };
  },
});

process.argv = [process.execPath, binary, ...args];
const { runCli } = await import(entry.href);
await runCli();
