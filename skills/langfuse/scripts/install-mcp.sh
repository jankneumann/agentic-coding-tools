#!/usr/bin/env bash
# Register Langfuse without reading credentials or storing them in config.
set -euo pipefail

usage() {
  cat <<'HELP'
Usage: install-mcp.sh [--repo-root DIR] [--host eu|us|jp|hipaa|self-hosted]
                      [--url URL] [--codex] [--grok] [--lock-read-only]
Updates Claude Code's project .mcp.json. Export LANGFUSE_SECRET_KEY before
launching each client. The selected host must match that project key.
  --codex, --grok    Also update the selected client's user-wide registration
  --host self-hosted Requires --url with the full MCP endpoint
  --lock-read-only   Deny three Claude prompt edits in existing project settings
Legacy selectors: --claude-only, --no-codex, --no-grok (use separately from opt-ins)
HELP
}

repo=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
template="$(dirname -- "$0")/../.mcp/mcp.json"
region=eu
custom_url=
codex=0
grok=0
legacy=0
skip_codex=0
skip_grok=0
deny=0
while (($#)); do
  case "$1" in
    --repo-root) repo="${2:?missing directory}"; shift ;;
    --host) region="${2:?missing region}"; shift ;;
    --url) custom_url="${2:?missing URL}"; shift ;;
    --codex) codex=1 ;;
    --grok) grok=1 ;;
    --claude-only) legacy=1; skip_codex=1; skip_grok=1 ;;
    --no-codex) legacy=1; skip_codex=1 ;;
    --no-grok) legacy=1; skip_grok=1 ;;
    --lock-read-only) deny=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done

if ((legacy)); then
  if ((codex || grok)); then usage >&2; exit 2; fi
  codex=$((1 - skip_codex))
  grok=$((1 - skip_grok))
fi
case "$region" in
  eu) url="https://cloud.langfuse.com/api/public/mcp" ;;
  us|jp) url="https://$region.cloud.langfuse.com/api/public/mcp" ;;
  hipaa) url="https://hipaa.cloud.langfuse.com/api/public/mcp" ;;
  self-hosted) url="${custom_url:?--host self-hosted requires --url}" ;;
  *) usage >&2; exit 2 ;;
esac
if [[ "$region" != self-hosted && -n "$custom_url" ]]; then usage >&2; exit 2; fi

require_command() {
  command -v "$1" >/dev/null || { echo "$1 is required" >&2; exit 1; }
}
require_command jq
if ((codex)); then require_command codex; fi
if ((grok)); then require_command grok; fi

settings="$repo/.claude/settings.json"
if ((deny)); then
  # This is a prompt-specific client rule, not server-side access control.
  if [[ ! -f "$settings" ]]; then
    echo "--lock-read-only requires existing .claude/settings.json" >&2
    exit 1
  fi
  jq -e '(.permissions.deny // []) | type == "array"' "$settings" >/dev/null
fi

mcp="$repo/.mcp.json"
entry=$(jq -ce --arg url "$url" '.mcpServers.langfuse | select(.headers.Authorization == "Bearer ${LANGFUSE_SECRET_KEY}") | .url = $url' "$template")
tmp=$(mktemp "$repo/.mcp.json.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
if [[ -f "$mcp" ]]; then
  jq -se --argjson entry "$entry" '
    if length == 1 and (.[0] | type == "object") then
      .[0] | .mcpServers.langfuse = $entry
    else error("Expected a single MCP configuration object") end
  ' "$mcp" > "$tmp"
else
  jq -n --argjson entry "$entry" '{mcpServers: {langfuse: $entry}}' > "$tmp"
fi
if ((deny)); then
  settings_tmp=$(mktemp "$settings.XXXXXX")
  trap 'rm -f -- "$tmp" "$settings_tmp"' EXIT
  jq -e '.permissions.deny = (((.permissions.deny // []) + [
    "mcp__langfuse__createTextPrompt",
    "mcp__langfuse__createChatPrompt",
    "mcp__langfuse__updatePromptLabels"
  ]) | unique)' "$settings" > "$settings_tmp"
  mv "$settings_tmp" "$settings"
  echo "Denied three prompt edits in Claude Code project settings."
fi
mv "$tmp" "$mcp"
echo "Updated $mcp"

# Let the clients own TOML parsing, replacement and config location.
if ((codex)); then
  codex mcp add langfuse --url "$url" --bearer-token-env-var LANGFUSE_SECRET_KEY
fi
if ((grok)); then
  grok mcp add --scope user --transport http langfuse "$url" \
    --header 'Authorization: Bearer ${LANGFUSE_SECRET_KEY}'
fi
echo 'Launch the selected clients with LANGFUSE_SECRET_KEY set and verify with listPrompts.'
