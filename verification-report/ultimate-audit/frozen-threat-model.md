# `_frozen` replacement threat model (HEAD 0697331)

## Question
Can `client._frozen = FrozenSecurityConfig(...)` be exploited by a normal caller?

## Evidence (code inspection + PoC)
- `_frozen` is written only in `client.connect()` (client.py:150) and test fixtures.
- Public API (`SicMcpClient`, `SicSemanticKernelPlugin`, `SicTools`,
  `ProtectedKernelTools`, `register_with_kernel`, `kernel.invoke`, `call_tool`)
  never writes `_frozen`.
- Public field mutations (`role`, `allow_writes`, `private_key`, `rpc_url`,
  `budget`, `approval_required`, `approval_token`) do NOT change authorization:
  all boundaries read `client.frozen_config()`.

## Threat classification
| Actor | Can replace `_frozen`? | Impact |
| --- | --- | --- |
| Normal plugin / Agent / tool-call input | NO | protected by single frozen config |
| Python code with direct object reference in same process | YES | same code can already set `client._mcp`, monkeypatch `call_tool`, or import `os` — arbitrary code execution; no in-process Python security boundary exists |
| Prompt injection / untrusted task text | NO | data only, no Python object reference |

## Verdict
**ACCEPTED RISK / NOT a normal-caller vulnerability.** Adding a write guard on
`_frozen` would raise effort slightly but cannot defend against an actor who
already has arbitrary Python attribute access; it would only break legitimate
test harness injection. Documented honestly rather than claiming in-process
immutability against arbitrary code.
