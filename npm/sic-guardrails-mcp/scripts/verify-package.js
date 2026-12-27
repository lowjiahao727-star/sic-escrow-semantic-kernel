#!/usr/bin/env node
"use strict";

const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const pkg = JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8"));
const required = [
  "bin/sic-guardrails-mcp.js",
  "examples/compatibility.md",
  "README.md",
  "LICENSE",
];
for (const relative of required) {
  if (!fs.existsSync(path.join(root, relative))) {
    throw new Error(`missing package file: ${relative}`);
  }
}
if (!pkg.bin?.["sic-guardrails-mcp"] || pkg.license !== "MIT") {
  throw new Error("invalid npm entrypoint or license metadata");
}
console.log(`sic-guardrails-mcp@${pkg.version} package surface: PASS`);
