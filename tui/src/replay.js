// A resumed session's earlier conversation, read from the transcript the CLI wrote
// (~/.claude/projects/<cwd>/<id>.jsonl), as the steps App replays through the same
// code that draws live messages:
//   { kind: 'user', text, images } a prompt and the images in it    -> pushUser
//   { kind: 'command', text }     a slash command ("/name args")    -> pushCommand
//   { kind: 'message', message }  an assistant message or a user
//                                 message carrying tool results      -> onMessage
//   { kind: 'attached', what }    a file or folder the prompt named -> attachedRow
//   { kind: 'turn', ms, at }      a finished turn (its "✻ ... for <dur> · done" line)
//   { kind: 'agentend', end }     a background agent's end (parseEnd)   -> pushText
//   { kind: 'workflowend', end }  a dynamic workflow's end (runEnd)   -> workflows.replay
//   { kind: 'compact' }           a compaction boundary: what came before is dropped
// Sidechain (subagent) and meta entries are not part of the main conversation, and
// harness-injected user text (reminders, notifications, command output) is skipped.

import { stripTabHint } from './route.js';
import { untagged } from './pastes.js';
import { parseEnd } from './agentrows.js';
import { isResumePrompt, isSavedNote, pausedRun, runEnd } from './workflows.js';
import { attached } from './attached.js';

const HARNESS = ['<system-reminder>', '<task-notification>', '<local-command-', '<command-message>', '<bash-', 'Caveat: ', '[Request interrupted'];

function userText(content) {
  if (typeof content === 'string') return content;
  if (!Array.isArray(content)) return '';
  return content.filter(b => b.type === 'text').map(b => b.text).join('\n');
}

// '[Image #3]' for each image of a prompt.
export const imageChips = c => (Array.isArray(c) && c.some(b => b.type === 'image') ? (userText(c).match(/\[Image #\d+\]/g) || []).slice(0, c.filter(b => b.type === 'image').length) : []);

// A message sent while Claude was working (the text typed with a plan's approval), or null.
export function sentMidTurn(e) {
  const a = e?.type === 'attachment' && !e.isSidechain ? e.attachment : null;
  return a?.type === 'queued_command' && a.commandMode === 'prompt' && a.origin?.kind === 'human' ? untagged(userText(a.prompt)) || null : null;
}

export function replaySteps(entries) {
  let steps = [];
  const noted = entries.some(isSavedNote);
  const paused = new Set(entries.map(e => (e?.type === 'user' ? pausedRun(userText(e.message?.content)) : null)).filter(Boolean));
  for (const e of entries) {
    if (!e || e.isSidechain) continue;
    if (isSavedNote(e)) { steps.push({ kind: 'workflowend', end: { note: e.content } }); continue; }
    // A run stopped by the user is told with the next prompt.
    const told = e.type === 'attachment' && e.attachment?.commandMode === 'task-notification' && runEnd(String(e.attachment.prompt), noted, paused);
    if (told) {
      const { note, ...end } = told, at = steps.at(-1)?.kind === 'user' ? steps.length - 1 : steps.length;
      if (note) steps.splice(at, 0, { kind: 'workflowend', end: { note } }); // it came when the run stopped
      steps.push({ kind: 'workflowend', end });
      continue;
    }
    if (e.type === 'system' && e.subtype === 'compact_boundary') { steps = [{ kind: 'compact' }]; continue; }
    if (e.type === 'system' && e.subtype === 'turn_duration') { steps.push({ kind: 'turn', ms: e.durationMs || 0, at: e.timestamp }); continue; }
    if (sentMidTurn(e)) { steps.push({ kind: 'user', text: sentMidTurn(e) }); continue; }
    if (attached(e)) { steps.push({ kind: 'attached', what: attached(e) }); continue; }
    if (e.isMeta || e.isCompactSummary || e.isVisibleInTranscriptOnly) continue;
    if (e.type === 'assistant' && e.message) { steps.push({ kind: 'message', message: { type: 'assistant', uuid: e.uuid, message: e.message } }); continue; }
    if (e.type !== 'user' || !e.message) continue;
    const c = e.message.content;
    if (Array.isArray(c) && c.some(b => b.type === 'tool_result')) { steps.push({ kind: 'message', message: { type: 'user', uuid: e.uuid, message: e.message, tool_use_result: e.toolUseResult } }); continue; }
    const own = untagged(stripTabHint(userText(c))).trimEnd(), text = own.trimStart();
    if (!text) continue;
    const cmd = /<command-name>([^<]*)<\/command-name>/.exec(text);
    if (cmd) {
      const args = /<command-args>([^<]*)<\/command-args>/.exec(text)?.[1]?.trim();
      const name = cmd[1].trim();
      steps.push({ kind: 'command', text: (name.startsWith('/') ? name : '/' + name) + (args ? ' ' + args : '') });
      continue;
    }
    const end = text.startsWith('<task-notification>') && parseEnd(text);
    if (end) { steps.push({ kind: 'agentend', end }); continue; }
    const run = text.startsWith('<task-notification>') && runEnd(text, noted, paused);
    if (run) { steps.push({ kind: 'workflowend', end: run }); continue; }
    if (text === '[Request interrupted by user]') { steps.push({ kind: 'message', message: { type: 'user', uuid: e.uuid, message: { content: [{ type: 'text', text }] } } }); continue; }
    if (HARNESS.some(h => text.startsWith(h)) || isResumePrompt(text)) continue;
    const images = imageChips(c);
    steps.push({ kind: 'user', text: own, ...(images.length ? { images } : {}) });
  }
  return steps;
}
