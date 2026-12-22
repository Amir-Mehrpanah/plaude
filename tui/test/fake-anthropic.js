#!/usr/bin/env node
// Fake Anthropic Messages API for offline testing. Scripted by keywords in the
// last user text: "spawn agents" -> two background Agent tool calls,
// "write file" -> a Write tool call (permission prompt), "SLOW" -> a reply
// streamed slowly (keeps a subagent running), "x:<name>" -> parity/replies.js,
// otherwise a short text reply. Port 0 takes a free one; FAKE_READY=1 prints it.
// FAKE_LIMITS="<5h fraction>,<7d fraction>" sends the plan's rate-limit headers, 1% more
// of the 5h window with each reply; FAKE_USAGE is JSON over a reply's usage. FAKE_BODIES is a
// file every request is written to, one JSON object a line.
import http from 'node:http';
import fs from 'node:fs';

import { scripted } from './parity/replies.js';

const port = Number(process.argv[2] || process.env.FAKE_PORT || 8765);
const log = process.env.FAKE_LOG;
let n = 0;

// The last user message's text and whether it is only a tool round-trip. A prompt
// sent after a rejected tool call (Escape on the permission prompt) arrives merged
// with that call's tool_result in one user message -- the API wants every tool_use
// answered first -- so a tool_result plus the user's own text is a new prompt, not
// a tool round-trip. Harness reminders riding along with a tool_result are not.
function lastUser(messages) {
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i];
    if (m.role !== 'user') continue;
    if (typeof m.content === 'string') return { text: m.content, toolResult: false };
    const texts = m.content.filter(b => b.type === 'text').map(b => b.text);
    const own = texts.filter(t => t.trim() && !t.trim().startsWith('<system-reminder>'));
    const tr = m.content.some(b => b.type === 'tool_result') && !own.length;
    return { text: texts.join('\n'), toolResult: tr };
  }
  return { text: '', toolResult: false };
}

function plan(body) {
  const last = lastUser(body.messages || []), { text, toolResult } = last;
  const script = scripted(body, last);
  if (script) return script;
  const toolNames = (body.tools || []).map(t => t.name);
  const agentTool = toolNames.includes('Agent') ? 'Agent' : 'Task';
  const sys = JSON.stringify(body.system || '');
  if ((!body.tools || body.tools.length === 0) && !/SLOW/.test(text)) {
    return { blocks: [{ type: 'text', text: 'Fake title' }] };
  }
  if (toolResult) return { blocks: [{ type: 'text', text: 'Done.' }] };
  // A quick first block, then a slow one: Claude Code writes each finished block
  // (with the message's usage) to the agent transcript, as a real reply's thinking
  // or first text block lands before the rest streams.
  if (/SLOW/.test(text)) return { blocks: [{ type: 'text', text: 'Starting.' }, { type: 'text', text: 'working slowly. '.repeat(12), slow: true }], slow: Number(process.env.FAKE_SLOW_MS || 60000) };
  if (/spawn agents/i.test(text)) {
    return { blocks: [1, 2].map(i => ({ type: 'tool_use', id: `toolu_ag${Date.now()}${i}`, name: agentTool,
      input: { description: `Sleeper ${i}`, prompt: `SLOW task number ${i}`, subagent_type: 'general-purpose', run_in_background: true } })) };
  }
  if (/write file/i.test(text)) {
    return { blocks: [{ type: 'tool_use', id: `toolu_w${Date.now()}`, name: 'Write', input: { file_path: process.env.FAKE_WRITE_PATH || '/tmp/fake-out.txt', content: 'hello\n' } }] };
  }
  return { blocks: [{ type: 'text', text: 'Hello from the fake model.' }] };
}

function limits() {
  if (!process.env.FAKE_LIMITS) return {};
  const [h, d] = process.env.FAKE_LIMITS.split(',').map(Number), p = 'anthropic-ratelimit-unified-', day = 86400;
  const today = Math.floor(Date.now() / 1000 / day) * day;
  return { [p + 'status']: 'allowed', [p + 'representative-claim']: 'five_hour', [p + 'reset']: String(today + 2 * day),
    [p + '5h-status']: 'allowed', [p + '5h-utilization']: String(h + n / 100), [p + '5h-reset']: String(today + 2 * day),
    [p + '7d-status']: 'allowed', [p + '7d-utilization']: String(d), [p + '7d-reset']: String(today + 5 * day) };
}
function sse(res, ev, data) { res.write(`event: ${ev}\ndata: ${JSON.stringify(data)}\n\n`); }
const sleep = ms => new Promise(r => setTimeout(r, ms));

const server = http.createServer(async (req, res) => {
  let raw = '';
  for await (const c of req) raw += c;
  if (log) fs.appendFileSync(log, `${req.method} ${req.url}\n`);
  if (!req.url.startsWith('/v1/messages')) { res.writeHead(200, { 'content-type': 'application/json' }); return res.end('{}'); }
  const body = raw ? JSON.parse(raw) : {};
  if (process.env.FAKE_BODIES) fs.appendFileSync(process.env.FAKE_BODIES, JSON.stringify(body) + '\n');
  if (req.url.startsWith('/v1/messages/count_tokens')) { res.writeHead(200, { 'content-type': 'application/json' }); return res.end('{"input_tokens":100}'); }
  // What the last message answers the model's tool calls with, to compare stock with the tui.
  const last = body.messages?.findLast(m => m.role === 'user')?.content;
  if (log && Array.isArray(last)) for (const b of last) if (b.type === 'tool_result') fs.appendFileSync(log, `RESULT ${JSON.stringify([b.is_error || false, b.content])}\n`);
  // And what the user sent, images by name only.
  if (log && body.tools?.length && last) fs.appendFileSync(log, `SENT ${JSON.stringify((Array.isArray(last) ? last : [{ type: 'text', text: last }]).filter(b => b.type === 'image' || b.type === 'text' && !b.text.startsWith('<system-reminder>')).map(b => b.text ?? '[image]'))}\n`);
  const p = plan(body);
  if (p.err) { res.writeHead(p.err, { 'content-type': 'application/json' }); return res.end(JSON.stringify({ type: 'error', error: { type: 'invalid_request_error', message: 'Fake bad request from the API' } })); }
  const id = `msg_fake${++n}`;
  const stopReason = p.blocks.some(b => b.type === 'tool_use') ? 'tool_use' : 'end_turn';
  const usage = { input_tokens: 100, output_tokens: 10, cache_creation_input_tokens: 0, cache_read_input_tokens: 0, ...JSON.parse(process.env.FAKE_USAGE || '{}') };
  if (!body.stream) {
    res.writeHead(200, { 'content-type': 'application/json', ...limits() });
    return res.end(JSON.stringify({ id, type: 'message', role: 'assistant', model: body.model, content: p.blocks, stop_reason: stopReason, stop_sequence: null, usage }));
  }
  res.writeHead(200, { 'content-type': 'text/event-stream', 'cache-control': 'no-cache', ...limits() });
  sse(res, 'message_start', { type: 'message_start', message: { id, type: 'message', role: 'assistant', model: body.model, content: [], stop_reason: null, stop_sequence: null, usage } });
  for (let i = 0; i < p.blocks.length; i++) {
    const b = p.blocks[i];
    if (b.type === 'text') {
      sse(res, 'content_block_start', { type: 'content_block_start', index: i, content_block: { type: 'text', text: '' } });
      const chunks = b.chunks || b.text.match(/.{1,16}/gs) || [''];
      for (const c of chunks) {
        if (p.slow && (b.slow || !p.blocks.some(x => x.slow))) await sleep(p.slow / chunks.length);
        if (res.destroyed) return;
        sse(res, 'content_block_delta', { type: 'content_block_delta', index: i, delta: { type: 'text_delta', text: c } });
      }
    } else if (b.type === 'thinking') {
      sse(res, 'content_block_start', { type: 'content_block_start', index: i, content_block: { type: 'thinking', thinking: '', signature: '' } });
      await sleep(1500);
      sse(res, 'content_block_delta', { type: 'content_block_delta', index: i, delta: { type: 'thinking_delta', thinking: b.thinking } });
      await sleep(1500);
      sse(res, 'content_block_delta', { type: 'content_block_delta', index: i, delta: { type: 'signature_delta', signature: b.signature } });
    } else {
      sse(res, 'content_block_start', { type: 'content_block_start', index: i, content_block: { type: 'tool_use', id: b.id, name: b.name, input: {} } });
      sse(res, 'content_block_delta', { type: 'content_block_delta', index: i, delta: { type: 'input_json_delta', partial_json: JSON.stringify(b.input) } });
    }
    sse(res, 'content_block_stop', { type: 'content_block_stop', index: i });
  }
  sse(res, 'message_delta', { type: 'message_delta', delta: { stop_reason: stopReason, stop_sequence: null }, usage: { output_tokens: 10 } });
  sse(res, 'message_stop', { type: 'message_stop' });
  res.end();
});
server.listen(port, '127.0.0.1', () => { if (process.env.FAKE_READY) console.log(`fake-anthropic listening on ${server.address().port}`); });
