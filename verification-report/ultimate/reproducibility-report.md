# Reproducibility report (Ultimate)

{
  "commit": "288bcc60666b9caeae3db11bc1120c5faaf368f8",
  "verified_environment": {
    "os": "Linux-6.6.118-android15-8-gebdfad32d749-ab15099304-4k-aarch64-with-glibc2.39",
    "python": "3.12.15",
    "node": "v24.22.1",
    "foundry": "1.11.0",
    "semantic_kernel": "1.48.0"
  },
  "python_matrix": {
    "3.11": "PASS (CI run on latest push)",
    "3.12": "PASS (local + CI)",
    "3.13": "PASS (CI run on latest push)"
  },
  "platforms": {
    "linux": "PASS (this environment, Android proot Ubuntu)",
    "macos": "NOT VERIFIED (no macOS host available)",
    "windows": "NOT VERIFIED (not required)"
  },
  "commands_verified": [
    {
      "cmd": "python3 -m pytest tests/ -q",
      "result": "213 passed",
      "exit": 0
    },
    {
      "cmd": "python3 examples/real_mcp_e2e.py",
      "result": "REAL_MCP_E2E PASS",
      "exit": 0
    },
    {
      "cmd": "python3 examples/security_showcase.py",
      "result": "15/15 PASS",
      "exit": 0
    },
    {
      "cmd": "python3 examples/concurrency_demo.py",
      "result": "CONCURRENCY 5/5 PASS",
      "exit": 0
    },
    {
      "cmd": "python3 examples/recovery_fault_demo.py",
      "result": "RECOVERY 5/5 PASS",
      "exit": 0
    },
    {
      "cmd": "./scripts/showcase.sh",
      "result": "SHOWCASE_PASS",
      "exit": 0
    },
    {
      "cmd": "bash scripts/verify-all.sh",
      "result": "VERIFY_ALL_PASS",
      "exit": 0
    }
  ],
  "dependency_locking": {
    "pyproject": "semantic-kernel>=1.48 (CI matrix pins Python versions)",
    "mcp": "npx sic-escrow-mcp@0.1.0 pinned via version.py",
    "sic_upstream": "commit 834b12def092c0008672f57defca35391e0a1e04"
  },
  "failure_exit_codes": "all scripts use set -e / explicit non-zero on assertion failure",
  "cleanup": "Anvil terminated in finally; temp SDK script removed in finally",
  "note": "No fabricated cross-platform claims; macOS NOT VERIFIED."
}
