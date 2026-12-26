#!/usr/bin/env node
// Thin npm launcher for the guarded SIC MCP stdio server (python3 -m sic_guardrails_mcp).
// If the Python package is missing, install it once from PyPI (SIC_GUARDRAILS_AUTO_INSTALL=0 disables).
const { spawn, spawnSync } = require("node:child_process");
const argv = process.argv.slice(2);
const py = process.env.SIC_GUARDRAILS_PYTHON || "python3";
const PKG = "sic-escrow-semantic-kernel==0.2.2";

function hasModule() {
  return spawnSync(py, ["-c", "import sic_guardrails_mcp"], { stdio: "ignore" }).status === 0;
}

if (!hasModule() && process.env.SIC_GUARDRAILS_AUTO_INSTALL !== "0") {
  console.error("[sic-guardrails-mcp] Python package missing; installing " + PKG);
  spawnSync(py, ["-m", "pip", "install", "--quiet", "--user", PKG], { stdio: "inherit" });
}
if (!hasModule()) {
  console.error("[sic-guardrails-mcp] run: " + py + " -m pip install " + PKG);
  process.exit(1);
}

const child = spawn(py, ["-m", "sic_guardrails_mcp", ...argv], { stdio: "inherit", env: process.env });
for (const sig of ["SIGINT", "SIGTERM"]) {
  process.on(sig, () => child.kill(sig));
}
child.on("exit", (code, signal) => {
  if (signal) process.kill(process.pid, signal);
  else process.exit(code ?? 0);
});
