#!/usr/bin/env bash
# Build a throwaway sandbox: config dir, project dir, sound stubs, hook log.
# Usage: source test/sandbox.sh <dir> <port>
SB=${1:?dir}; PORT=${2:-8765}
mkdir -p "$SB/cfg" "$SB/proj" "$SB/stubs"
for s in notify-send paplay aplay pw-play canberra-gtk-play; do
  printf '#!/bin/sh\necho "%s $*" >> "%s/sounds.log"\n' "$s" "$SB" > "$SB/stubs/$s"; chmod +x "$SB/stubs/$s"
done
KEY=sk-ant-api03-fakefakefakefakefakefakefakefakefake-AAAAAAAA
cat > "$SB/cfg/.claude.json" <<J
{"hasCompletedOnboarding":true,"theme":"dark","numStartups":5,"customApiKeyResponses":{"approved":["${KEY: -20}"],"rejected":[]},
 "projects":{"$SB/proj":{"hasTrustDialogAccepted":true,"hasCompletedProjectOnboarding":true,"allowedTools":[]}},
 "autoUpdates":false,"hasSeenTasksHint":true,"tipsHistory":{},"lastReleaseNotesSeen":"2.1.353","officialMarketplaceAutoInstallAttempted":true}
J
mkdir -p "$SB/cfg/commands" "$SB/cfg/skills/hello-skill"
printf -- '---\ndescription: Say ping\n---\nReply with the word pong.\n' > "$SB/cfg/commands/ping.md"
printf -- '---\nname: hello-skill\ndescription: A test skill\n---\nSay hello.\n' > "$SB/cfg/skills/hello-skill/SKILL.md"
cat > "$SB/cfg/settings.json" <<J
{"permissions":{"defaultMode":"default"},"hooks":{
 "SessionStart":[{"hooks":[{"type":"command","command":"echo SessionStart >> $SB/hooks.log"}]}],
 "UserPromptSubmit":[{"hooks":[{"type":"command","command":"echo UserPromptSubmit >> $SB/hooks.log"}]}],
 "PreToolUse":[{"matcher":"*","hooks":[{"type":"command","command":"echo PreToolUse >> $SB/hooks.log"}]}],
 "Stop":[{"hooks":[{"type":"command","command":"echo Stop >> $SB/hooks.log; paplay stop.oga"}]}],
 "SubagentStop":[{"hooks":[{"type":"command","command":"echo SubagentStop >> $SB/hooks.log"}]}]},
 "statusLine":{"type":"command","command":"echo STATUS-LINE-OK"}}
J
export PATH="$SB/stubs:$PATH" CLAUDE_CONFIG_DIR="$SB/cfg" ANTHROPIC_BASE_URL="http://127.0.0.1:$PORT" ANTHROPIC_API_KEY="$KEY"
unset CLAUDECODE CLAUDE_CODE_SSE_PORT CLAUDE_CODE_ENTRYPOINT VSCODE_GIT_IPC_HANDLE VSCODE_GIT_ASKPASS_NODE VSCODE_GIT_ASKPASS_MAIN
export FAKE_WRITE_PATH="$SB/proj/fake-out.txt"
export DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_TELEMETRY=1
