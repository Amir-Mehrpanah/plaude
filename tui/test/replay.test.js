import test from 'node:test';
import assert from 'node:assert/strict';
import { replaySteps } from '../src/replay.js';

const u = (content, extra = {}) => ({ type: 'user', message: { role: 'user', content }, ...extra });
const a = content => ({ type: 'assistant', message: { role: 'assistant', content } });

test('replay: prompts, replies, tools and commands in order', () => {
  const steps = replaySteps([
    { type: 'summary' },
    u('<local-command-caveat>Caveat: ...</local-command-caveat>', { isMeta: true }),
    u('<command-name>/ping</command-name>\n<command-message>ping</command-message>\n<command-args></command-args>'),
    u('first prompt'),
    a([{ type: 'text', text: 'Hello.' }]),
    { type: 'system', subtype: 'turn_duration', durationMs: 1500, timestamp: '2026-01-01T00:00:00Z' },
    { type: 'system', subtype: 'stop_hook_summary' },
    a([{ type: 'tool_use', id: 't1', name: 'Write', input: { file_path: 'x' } }]),
    u([{ type: 'tool_result', tool_use_id: 't1', content: 'ok' }]),
    u('<system-reminder>x</system-reminder>'),
    u([{ type: 'text', text: 'second prompt' }]),
    { ...a([{ type: 'text', text: 'sub' }]), isSidechain: true },
  ]);
  assert.deepEqual(steps.map(s => s.kind === 'message' ? s.message.type : s.kind + ':' + s.text),
    ['command:/ping', 'user:first prompt', 'assistant', 'turn:undefined', 'assistant', 'user', 'user:second prompt']);
});

test('replay: a compaction boundary drops what came before', () => {
  const steps = replaySteps([u('old'), a([{ type: 'text', text: 'old reply' }]),
    { type: 'system', subtype: 'compact_boundary' }, u('summary', { isCompactSummary: true }), u('new')]);
  assert.deepEqual(steps.map(s => s.kind + (s.text ? ':' + s.text : '')), ['compact', 'user:new']);
});
