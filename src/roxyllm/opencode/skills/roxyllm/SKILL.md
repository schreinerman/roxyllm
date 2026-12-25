---
name: RoxyLLM OpenCode configuration
description: Configure OpenCode to use RoxyLLM with an account-scoped opencode.json while keeping provider credentials private.
---

# RoxyLLM OpenCode configuration

Use this skill when OpenCode should call models through RoxyLLM.

## Prerequisites

- The `roxyllm` CLI and OpenCode are installed.
- You have the proxy URL and the client's own proxy key.
- Keep the key in an environment variable or on stdin. Never put it in argv,
  a skill file, a chat message, or a log.

## Download the OpenCode configuration

```bash
export ROXYLLM_PROXY_KEY='<client-proxy-key>'
roxyllm download opencode-config \
  --url http://127.0.0.1:8000 \
  --key-env ROXYLLM_PROXY_KEY
```

The default target is `$XDG_CONFIG_HOME/opencode/opencode.json`, or
`~/.config/opencode/opencode.json` when `XDG_CONFIG_HOME` is unset. Use
`-f/--file` to select another file. An existing target is backed up and then
replaced; the command does not merge unrelated settings. The export contains
the client's own key and the proxy URL, but no provider credentials. Keep the
file private.

## Use the exported configuration

1. Start OpenCode from the directory containing the selected `opencode.json`
   when using a project-local target.
2. List the available models with `opencode models`.
3. Select a model using the provider/model handle from the export, for example
   `opencode run -m '<provider>/<model>' 'Reply with OK'`.
4. Do not invent or manually copy provider credentials. The RoxyLLM proxy uses
   the registered provider credential on the server.

The export includes OpenCode's V2 `providers` block and the legacy `provider`
block for compatibility. Keep `modelID` and the exported `apiKey` unchanged.
After key rotation, use `roxyllm apikey rotate --update-opencode` with the
current key from `ROXYLLM_PROXY_KEY` or stdin; do not place the key in argv.

## Verify

Run `roxyllm proxy --version`, `opencode --version`, and `opencode models`.
A successful model listing does not prove a live provider request; verify a
chat request separately when that is required.
