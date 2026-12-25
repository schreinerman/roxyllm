---
name: RoxyLLM CLI
description: Use the roxyllm CLI to manage providers, models, accounts, proxy keys, bridges, and OpenCode configuration safely.
---

# RoxyLLM CLI

Use this skill when the user asks to configure or operate RoxyLLM.

## Safety rules

- Read `roxyllm <command> --help` before using an unfamiliar command or flag.
- Never put a proxy key, provider credential, or bridge token in argv, this
  skill, a chat message, or a log. Use the documented environment-variable or
  stdin options, such as `ROXYLLM_PROXY_KEY` and `--key-env`.
- Generated keys and tokens are shown once. Do not repeat them or ask for them
  to be printed again.
- Provider credentials remain on the RoxyLLM server. The client key is never
  forwarded to a provider.

## Common workflows

```bash
# Inspect the CLI and current operator configuration.
roxyllm proxy --help
roxyllm proxy provider list

# Register a provider without placing its credential in argv.
roxyllm proxy provider add --type vllm --name Local \
  --base-url http://127.0.0.1:8001 --credential-env MY_PROVIDER_KEY
roxyllm proxy model scan <provider_id>

# Create an account, select its providers/models, and create a client key.
roxyllm proxy account add --name team-a --provider-id <provider_id>
roxyllm proxy key add <account_id> --label client-a

# Download an OpenCode configuration using the client's own key.
export ROXYLLM_PROXY_KEY='<client-proxy-key>'
roxyllm download opencode-config --url http://127.0.0.1:8000 \
  --key-env ROXYLLM_PROXY_KEY

# Rotate or invalidate that key without putting it in argv.
roxyllm apikey rotate --url http://127.0.0.1:8000 \
  --key-env ROXYLLM_PROXY_KEY --update-opencode
roxyllm apikey invalidate --url http://127.0.0.1:8000 \
  --key-env ROXYLLM_PROXY_KEY
```

For a local provider behind NAT, use `roxyllm bridge` with a bridge token from
an environment variable. See `roxyllm bridge --help` and the bridge guide.

## Install the OpenCode skills

When OpenCode is installed, RoxyLLM's source installer installs the `roxyllm`
and `roxyllm-cli` skills globally. After a pip or wheel installation, run:

```bash
roxyllm opencode install-skills
```

The command checks for OpenCode, writes only the packaged skill files below
OpenCode's global `skills` directory, and leaves `opencode.json` unchanged. It
does nothing when OpenCode is not installed and refuses to overwrite a
different existing skill.

## Verify

Use `roxyllm proxy --version`, the relevant list command, and `opencode models`
as checks. Do not claim a live provider or bridge works without an actual
successful request.
