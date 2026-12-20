// Screens vs pane captures of Claude Code 2.1.353 on the fake API (120 cols).
import test from 'node:test';
import assert from 'node:assert/strict';
import { strip } from '../src/ansi.js';
import { modelScreen, modelKey, renderModel, configScreen, configKey, renderConfig, windowRows, shortName } from '../src/screens.js';

const models = [
  { value: 'default', displayName: 'Default (recommended)', description: 'Use the default model (currently Opus 5.5) · $4/$20 per Mtok', supportsEffort: true },
  { value: 'opus', displayName: 'Opus', description: 'Opus 5.5 · For complex work and everyday tasks · $4/$20 per Mtok', supportsEffort: true },
  { value: 'fable', displayName: 'Fable', description: 'Fable 5.2 · For your toughest challenges · $8/$40 per Mtok', supportsEffort: true },
  { value: 'sonnet', displayName: 'Sonnet', description: 'Sonnet 5.5 · Most efficient for simpler tasks · $2/$10 per Mtok', supportsEffort: true, resolvedModel: 'claude-sonnet-5-5' },
  { value: 'haiku', displayName: 'Haiku', description: 'Haiku 5.5 · Fastest for quick answers · $0.10/$0.50 per Mtok ($0.50/$2.50 for prompts over 100k)', supportsEffort: true },
];
const plain = l => l.map(x => strip(x).replace(/\s+$/, ''));

test('/model matches the 2.1.353 capture', () => {
  const p = modelScreen({ models, current: 'default' });
  const out = plain(renderModel(p, 120));
  assert.deepEqual(out.slice(1), [
    '  Select model',
    '  Your pick is the default for new sessions. For other models, use --model.',
    '',
    '  ❯ 1. Default (recommended) ✔  Use the default model (currently Opus 5.5) · $4/$20 per Mtok',
    '    2. Opus                     Opus 5.5 · For complex work and everyday tasks · $4/$20 per Mtok',
    '    3. Fable                    Fable 5.2 · For your toughest challenges · $8/$40 per Mtok',
    '    4. Sonnet                   Sonnet 5.5 · Most efficient for simpler tasks · $2/$10 per Mtok',
    '    5. Haiku                    Haiku 5.5 · Fastest for quick answers · $0.10/$0.50 per Mtok ($0.50/$2.50 for prompts',
    '                                over 100k)',
    '',
    '  ◐ Medium effort (default) ←/→ to adjust',
    '',
    '  ↑/↓ to navigate · s to use this session only · enter to save · esc to cancel',
  ]);
  assert.equal(out[0], '▔'.repeat(120));
  assert.ok(renderModel(p, 120)[6].includes('\x1b[38;5;174mFable 5.2'));
  modelKey(p, { name: 'right' }); assert.match(plain(renderModel(p, 120))[11], /● High effort ←/);
  modelKey(p, { name: 'right' }); assert.match(plain(renderModel(p, 120))[11], /◉ xHigh effort ←/);
  for (let i = 0; i < 3; i++) modelKey(p, { name: 'left' });
  assert.match(plain(renderModel(p, 120))[11], /○ Low effort ←/);
  for (let i = 0; i < 3; i++) modelKey(p, { name: 'down' });
  const a = modelKey(p, { name: 'return' });
  assert.equal(a.type, 'save'); assert.equal(a.model.value, 'sonnet'); assert.equal(a.effort, 'low');
  assert.equal(shortName(models[0]), 'Opus 5.5'); assert.equal(shortName(a.model), 'Sonnet 5.5');
});

test('/config Config tab matches the 2.1.353 capture', () => {
  const p = configScreen({ settings: {}, global: { theme: 'dark' } }); p.rows = 35;
  let out = plain(renderConfig(p, 120));
  assert.equal(out[1], '  Settings  Status   Config   Usage   Stats');
  assert.equal(out[3], '  ⌕ Search settings…');
  assert.equal(out[5], '  ❯ Auto-compact                                on');
  assert.equal(out[6], '    Auto-compact window                         auto (400k tokens) ›');
  assert.equal(out[29], '    Open agents view by default                 off');
  assert.equal(out.at(-1), '  ↓ to navigate · ↑ to switch tabs · esc to go back');
  configKey(p, { name: 'down' });
  out = plain(renderConfig(p, 120));
  assert.equal(out.at(-1), '  ↑/↓ to navigate · space to toggle · / to search · esc to close');
  const ch = configKey(p, { name: 'space', seq: ' ' });
  assert.deepEqual([ch.key, ch.value], ['autoCompactEnabled', false]);
  out = plain(renderConfig(p, 120));
  assert.equal(out[5], '  ❯ Auto-compact                                off');
  assert.equal(out[6], '    Auto-compact window                         auto ›');
  assert.equal(configKey(p, { name: 'escape' }).type, 'close');
});

test('/config search, tabs and scrolling', () => {
  const p = configScreen({ settings: {} });
  for (const c of 'zzz') configKey(p, { name: c, seq: c });
  let out = plain(renderConfig(p, 120));
  assert.equal(out[5], '  No settings match "zzz"');
  assert.equal(out.at(-1), '  ↓ to navigate · ↑ to switch tabs · esc to clear');
  configKey(p, { name: 'escape' }); configKey(p, { name: 'up' });
  assert.equal(plain(renderConfig(p, 120)).at(-1), '  ↓ to navigate · ←/→ to switch · esc to close');
  assert.ok(renderConfig(p, 120)[1].includes('\x1b[38;5;16m\x1b[48;5;153m Config '));
  configKey(p, { name: 'right' }); assert.equal(plain(renderConfig(p, 120))[1], "  Settings  Status   Config   Usage   Stats"); assert.ok(renderConfig(p, 120)[1].includes("\x1b[48;5;153m Usage "));
  assert.deepEqual(windowRows(42, 29, 0, 26), { top: 6, count: 24 });
  assert.deepEqual(windowRows(42, 0, 0, 26), { top: 0, count: 25 });
});
