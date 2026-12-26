#!/usr/bin/env node
// <100 lines: spawn the verified Python guardrails MCP stdio server.
// Installs/uses `sic-escrow-semantic-kernel==0.1.4` from PyPI (which ships
// `sic_guardrails` and all framework adapters).
const { spawn } = require("node:child_process");
const argv = process.argv.slice(2);
const py = process.env.SIC_GUARDRAILS_PYTHON || "python3";
const args = ["-m", "sic_guardrails_mcp", ...argv];
const child = spawn(py, args, { stdio: "inherit", env: process.env });
for (const sig of ["SIGINT", "SIGTERM"]) {
  process.on(sig, () => child.kill(sig));
}
child.on("exit", (code, signal) => {
  if (signal) process.kill(process.pid, signal);
  else process.exit(code ?? 0);
});
