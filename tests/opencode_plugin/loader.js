const stubs = new Map([
  ["@opencode/plugin", "./stubs/plugin.js"],
  ["@opencode/plugin/rpc", "./stubs/rpc.js"],
  ["@opencode/plugin/tui", "./stubs/tui.js"],
]);

export async function resolve(specifier, context, nextResolve) {
  const stub = stubs.get(specifier);
  if (stub) {
    return {
      url: new URL(stub, import.meta.url).href,
      shortCircuit: true,
    };
  }
  return nextResolve(specifier, context);
}
