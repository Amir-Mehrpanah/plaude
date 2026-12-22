// The slash commands as the menu shows them (src/menu.js). The engine reports its commands
// for programs, with other texts for some than Claude Code 2.1.354 has in its own menu:
// those texts are kept here. Only commands that work in the tui are listed.
import { readGlobalConfig } from './settings.js';

const TEXT = {
  'auto-mode-setup': 'Teach auto mode about your environment',
  batch: 'Plan a large change; background agents each open a PR',
  'claude-api': 'Build and debug apps that use the Claude API',
  'code-review': 'Review the current diff or a PR for bugs',
  config: 'Open settings',
  context: 'Show what fills the context',
  dataviz: 'Chart and dashboard design guidance',
  debug: 'Turn on debug logging and investigate problems',
  'deep-research': '[dynamic workflow] Deep research harness — fan-out web searches, fetch sources, adversarially verify claims, synthesize a cited report.',
  doctor: 'Health-check your setup and fix issues: installation, unused extensions, duplicated or bloated memory files, slow hooks, updates, permissions',
  exit: 'Exit the CLI',
  'fewer-permission-prompts': 'Pre-approve safe read-only commands based on your usage',
  goal: 'Set a goal Claude checks before stopping',
  loop: 'Repeat a prompt or command on an interval (e.g. /loop 5m /foo)',
  'plugin-authoring': 'Write a mod: a live pane, view or behaviour change in Claude Code',
  resume: 'Resume a previous session',
  run: 'Launch this project’s app to see your change working',
  'run-skill-generator': 'Create a skill that knows how to run this project’s app',
  simplify: 'Clean up the changed code without changing behavior',
  'update-config': 'Change settings: hooks, permissions, environment variables',
  usage: 'Show session cost, plan usage, and activity stats',
  verify: 'Try your change and report if it works',
  'workflow-authoring': 'Load the reference for writing Workflow tool scripts',
};
const HINT = {
  context: '[all]', goal: '[<condition> | clear]', focus: '',
  'auto-mode-setup': '', 'code-review': '[low|medium|high|xhigh|max] [<pr#>|<branch>|<path>]', config: '[key=value]',
  effort: '[low|medium|high|xhigh|max|auto|ultracode [on|off]]', mcp: '[reconnect|enable|disable (<server>|all)]', model: '[model]',
};
const ALIASES = { exit: ['quit'], resume: ['continue'] };
// Prompts that come with Claude Code: listed last, and found by their long text.
const BUNDLED = new Set(['batch', 'claude-api', 'code-review', 'dataviz', 'debug', 'deep-research', 'doctor', 'fewer-permission-prompts', 'init', 'insights',
  'loop', 'plugin-authoring', 'run', 'run-skill-generator', 'security-review', 'simplify', 'team-onboarding', 'update-config', 'verify', 'workflow-authoring']);
// Known to the engine and not in Claude Code's menu either.
const HIDDEN = /^(__.*|agents|heapdump|workflow-launch-exec)$/;
// Claude Code's own that the tui does not have: the engine says so itself, without a request
// to the API, so they are not "unknown".
const ELSEWHERE = new Set(('add-dir allowed-tools autofix-pr background bg branch btw bug cd checkpoint chrome copy desktop diff export feedback fork hooks ide '
  + 'install-github-app install-slack-app keybindings login logout memory mobile permissions plan plugin plugins powerup privacy-settings radio release-notes remote-control '
  + 'remote-env rewind sandbox scroll-speed skills status statusline stickers subtask tasks teleport terminal-setup theme tui upgrade voice').split(' '));

// `local`: the tui's own commands, { name: '/x', description }; `engine`: supportedCommands().
export function commandList(local, engine) {
  const own = local.map(c => ({ ...c, name: c.name.slice(1), builtin: true }));
  const all = [...own.filter(c => !engine.some(e => e.name === c.name)), ...engine];
  const list = all.filter(c => !HIDDEN.test(c.name)).map(c => {
    const std = c.builtin, description = (std && TEXT[c.name]) || c.description || '';
    const group = !std ? 1 : BUNDLED.has(c.name) ? 2 : 0;
    return { name: '/' + c.name, description, hint: (std && HINT[c.name]) ?? c.argumentHint ?? '', aliases: c.aliases || ALIASES[c.name] || [],
      group, find: group ? c.description || '' : description };
  });
  return list.sort((a, b) => a.group - b.group || (a.name < b.name ? -1 : 1));
}

// What a name is found by: exact, start of the name (shortest first), start of an alias.
export function rank(c, q) {
  const n = c.name.slice(1).toLowerCase();
  if (n === q) return [0, 0];
  if (c.aliases.includes(q)) return [1, 0];
  if (n.startsWith(q)) return [2, n.length];
  const a = c.aliases.filter(x => x.startsWith(q)).map(x => x.length);
  return a.length ? [3, Math.min(...a)] : [4, 0];
}

// Skills and commands used lately stand first under a bare "/", as Claude Code counts them.
export function recent(list, usage = readGlobalConfig().skillUsage || {}, now = Date.now()) {
  const score = c => { const u = c.group && usage[c.name.slice(1)]; return u ? u.usageCount * Math.max(0.1, 0.5 ** ((now - u.lastUsedAt) / 86400000 / 7)) : 0; };
  const top = list.map(c => [score(c), c]).filter(x => x[0] > 0).sort((a, b) => b[0] - a[0]).slice(0, 5).map(x => x[1]);
  return [...top, ...list.filter(c => !top.includes(c))];
}

// ---- values after a command: { rows shown at most, items: [text, description] }
const FLAGS = [['--include-nits', 'Also show nits'], ['--include-pre-existing', 'Also show bugs already there'], ['--stack', 'Review each branch of the stack'],
  ['--max-findings', 'Set a limit: a number or all'], ['--fix', 'Apply the fixes'], ['--comment', 'Post findings on the PR']];
const EFFORT = [['low', 'Quick, straightforward implementation with minimal overhead'], ['medium', 'Balanced approach with standard implementation and testing'],
  ['high', 'Comprehensive implementation with extensive testing and documentation'], ['xhigh', 'Deeper reasoning than high, just below maximum (on supported models)'],
  ['max', 'Maximum capability with deepest reasoning. May use excessive tokens resulting in long response times or overthinking. Use sparingly for the hardest tasks.'],
  ['auto', 'Use the default level'], ['ultracode', 'Dynamic workflows on every task, this session only']];
const MCP = [['reconnect', 'Reconnect a server'], ['enable', 'Turn a server on'], ['disable', 'Turn a server off']];
const CONFIG = [...['autoCompact', 'autoConnectIde', 'autoScroll', 'checkpoints', 'copyFullResponse', 'copyOnSelect', 'defaultToAgentsView'].map(k => [k, 'true | false']),
  ['editor', 'normal | vim'], ...['externalEditorContext', 'gitignore', 'idleCompaction'].map(k => [k, 'true | false']),
  ['language', 'Any language name or ISO code (e.g. \'ja\'); use \'default\' for English.']];

export function values(name, args, app) {
  if (name === '/code-review') {
    const last = /(?:^|\s)(\S*)$/.exec(args)[1];
    return { limit: 6, typed: last, pick: true, items: !last || last.startsWith('--') ? FLAGS : [] };
  }
  const key = /^(\w+)=/.exec(args)?.[1];
  const items = name === '/model' ? (app.models || []).map(m => [m.value, m.description || ''])
    : name === '/effort' ? EFFORT : name === '/mcp' ? MCP
    : name === '/color' ? 'red blue green yellow purple orange pink cyan default'.split(' ').map(c => [c, ''])
    : name !== '/config' ? []
    : !key ? CONFIG.map(([k, d]) => [k + '=', d])
    : (CONFIG.find(([k]) => k === key)?.[1] || '').split(' | ').filter((v, i, a) => a.length > 1).map(v => [`${key}=${v}`, '']);
  return { limit: 5, typed: args, items };
}

// ---- a name that is no command
export function isKnown(list, engine, name) {
  return ELSEWHERE.has(name) || engine.some(c => c.name === name || c.aliases?.includes(name)) || list.some(c => c.name === '/' + name || c.aliases.includes(name));
}
export function meant(list, name) {
  let best = null, least = 3;
  for (const n of [...list.map(c => c.name.slice(1)), ...list.flatMap(c => c.aliases)]) {
    if (Math.abs(n.length - name.length) >= least) continue;
    const d = distance(name, n);
    if (d < least) { least = d; best = n; }
  }
  return best;
}
function distance(a, b) {
  let row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const next = [i];
    for (let j = 1; j <= b.length; j++) next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (a[i - 1] !== b[j - 1]));
    row = next;
  }
  return row[b.length];
}
