// The TUI: state, rendering (fullscreen alt-screen or inline), key handling.
import fs from 'node:fs';
import path from 'node:path';
import { spawn, spawnSync, execFileSync } from 'node:child_process';
import os from 'node:os';
import { C, fg, bg, bold, faint, width, truncate, wrap, strip, padEnd, overlay, pinned, fit, marking, unmark } from './ansi.js';
import { md, mdKept } from './md.js';
import { footer, fmtDuration, fmtTokens, usageTotal } from './footer.js';
import { startEngine, resolveClaude, engineVersion } from './engine.js';
import * as S from './settings.js';
import { replaySteps } from './replay.js';
import { Editor } from './editor.js';
import { inputWidth } from './inputwrap.js';
import { Vim } from './vim.js';
import { leftState } from './plaude.js';
import { loadTabKeys, matchTabKey, mainKeyLabel } from './tabkeys.js';
import { Tabs, ThreadModel, threadLinesAsync } from './tabs.js';
import { Route, promptHash } from './route.js';
import { tail, chatEntry } from './jsonl.js';
import { Wheel } from './wheel.js';
import { goesAt, settle, endLine, INTERRUPTED, hover, mouse as rowMouse } from './agentrows.js';
import { readResult, resultRows, stoppedRows, interruptedRow, oneLine, shellOutput } from './results.js';
import { isEdit, editTitle, editDot, editPrompt, editResult, editBlocks } from './diff.js';
import { headRows, blockRows, textRows, optionRows } from './promptrows.js';
import { LiveText } from './stream.js';
import { StatusInfo, lastUsage } from './statusjson.js';
import { Workflows, askWorkflow, waitingFor } from './workflows.js';
import { askScreen, askKey, askClick, askHeld, askResult, askTyped, renderAsk, askLines, rememberAsk, isAsk, refusal } from './ask.js';
import { hold, holding, heldKey, heldRows, early, twice, armed, AGAIN } from './hold.js';
import { visible, removedNote } from './invisible.js';
import { editorCommand, editText } from './extedit.js';
import * as select from './select.js';
import { askPlan, planLines, planBox, planTitle, planPreview, isPlanExit, isPlanFile, rememberPlan, saidWith } from './plan.js';
import { Drafts } from './drafts.js';
import { suspend } from './suspend.js';
import { modelScreen, modelKey, renderModel, shortName, configScreen, configKey, renderConfig } from './screens.js';

const SPIN = ['·', '✢', '✳', '✶', '✻', '✽', '✽', '✻', '✶', '✳', '✢', '·'];
const TRANSCRIPT_SHORTCUTS = ['↑/↓/j/k to scroll · ctrl+u/d to move half a page · space/b to move a page · g/G to go to top/bottom', 'v to open in $EDITOR', 'ctrl+o, esc or q to exit transcript', 'any key to close this help'];
const VERBS = ['Infusing', 'Churning', 'Pondering', 'Brewing', 'Cogitating', 'Musing', 'Simmering', 'Percolating', 'Mulling', 'Noodling', 'Conjuring', 'Crafting'];
const KILL_MS = 3000; // how long the first ctrl+x ctrl+k counts
// A prompt taller than the screen says how much of it stands above.
const moreAbove = n => fg(C.yellow, ` ↑ ${n} more line${n === 1 ? '' : 's'} `);
const MODES = ['default', 'acceptEdits', 'plan', 'auto'];
const LOCAL_CMDS = [
  { name: '/clear', description: 'Clear conversation history and free up context' },
  { name: '/exit', description: 'Exit the REPL' },
  { name: '/resume', description: 'Resume a conversation' },
  { name: '/help', description: 'Show help and available commands' },
  { name: '/workflows', description: 'Browse running and completed workflows' },
];

export class App {
  constructor(opts) {
    this.opts = opts;
    this.cwd = opts.cwd;
    this.out = opts.stdout || process.stdout;
    this.inp = opts.stdin || process.stdin;
    this.fullscreen = opts.fullscreen;
    this.tabKeys = opts.tabKeys || loadTabKeys();
    // Thread tabs (src/tabs.js): the model is refreshed by pollThreads() on a timer.
    this.tabs = new Tabs();
    this.threadModel = opts.threadModel || new ThreadModel();
    // One input (src/route.js): the tab typed on is a hint (hooks/tabhint.py hands it to
    // Claude from the per-message @plaude_tab_<hash>); a mismatch shows a notice.
    this.route = new Route();
    this.threadModel.onView = v => { this.tabs.setView(v); this.route.check(v); this._threadChecked = 0; this.render(); };
    this._threadCache = new Map(); // tab N -> its last built view (threadBody)
    this.settings = S.loadSettings(this.cwd);
    this.permissionMode = opts.permissionMode || this.settings.permissions?.defaultMode || 'default';
    this.lines = []; // committed transcript items: {lines(cols)=>string[]}
    this.agents = new Map();
    this.workflows = new Workflows(this); // src/workflows.js
    this.focus = 'input';
    this.agentSel = 0;
    this.viewing = 'main';
    this.busy = false; this.turnStart = 0; this.turnTokens = 0; this.verb = VERBS[0];
    this.editor = new Editor(S.loadHistory(this.cwd));
    this.editor.save = t => S.appendHistory(this.cwd, t, this.sessionId);
    this.drafts = new Drafts(this); // src/drafts.js
    this.vim = this.settings.editorMode === 'vim' ? new Vim(this.editor) : null;
    this.transcriptMode = false; this.search = null;
    this.prompt = null; this.asks = []; this.statusLine = []; // asks: prompts waiting for this one
    this.status = new StatusInfo(() => this.refreshStatusLine());
    this.sessionId = opts.resume || null;
    this.commands = [...LOCAL_CMDS];
    this.scroll = 0; // rows from the bottom
    this.seen = 0; // how many of this.lines were there when the view left the bottom
    this.wheel = new Wheel();
    this.liveHeight = 0; this.printed = 0;
    this.streamText = new Map(); this.toolBlocks = new Map(); this.toolItems = new Map(); this.drawn = new Set();
    this.live = null; this.said = []; // the reply being written; finished ones a thread's view lacks
    this.model = opts.model || this.settings.model || '';
    this.version = engineVersion(resolveClaude());
  }

  // The mode plan mode was entered from is what leaving it goes back to (src/plan.js).
  get permissionMode() { return this._mode; }
  set permissionMode(m) { if (m === 'plan' && this._mode !== 'plan') this.beforePlan = this._mode; this._mode = m; }

  // ---- state facade used by footer.js
  get st() {
    const self = this;
    return { input: this.editor.view(), focus: this.focus, agentSel: this.agentSel, viewing: this.viewing, agents: this.agents, workflows: this.workflows,
      permissionMode: this.permissionMode, busy: this.busy, statusLine: this.statusLine, prompt: this.prompt,
      bashMode: this.editor.text.startsWith('!'), suggestions: this.suggestions(), suggestionSel: this.sugSel || 0,
      agentOrder: () => self.agentOrder(), vimMode: this.vim?.mode, screenRows: this.out?.rows || 24, fullscreen: this.fullscreen,
      thread: this.viewing === 'main' ? this.tabs.current() : null, mainKey: mainKeyLabel(this.tabKeys),
      exitHint: this.drafts.exitHint(), help: this.drafts.help && (cols => this.drafts.helpRows(cols)) };
  }
  agentOrder() {
    const now = Date.now();
    const ids = [...this.agents.values()].filter(a => goesAt(a, this.viewing) > now).sort((a, b) => b.seq - a.seq).map(a => a.id);
    return [...ids, ...(this.workflows?.rowIds(now) || [])];
  }
  suggestions() {
    if (this.focus !== 'input' || this.prompt) return [];
    const t = this.editor.text;
    if (/^\/\S*$/.test(t)) return this.commands.filter(c => c.name.startsWith(t)).slice(0, 8);
    const m = /(?:^|\s)@(\S*)$/.exec(t);
    if (m) return this.fileMatches(m[1]).map(f => ({ name: '@' + f, description: '' }));
    return [];
  }
  fileMatches(q) {
    if (!this._files) {
      try { this._files = execFileSync('git', ['ls-files'], { cwd: this.cwd, encoding: 'utf8', timeout: 3000 }).split('\n').filter(Boolean); }
      catch { try { this._files = fs.readdirSync(this.cwd); } catch { this._files = []; } }
    }
    const ql = q.toLowerCase();
    return this._files.filter(f => f.toLowerCase().includes(ql)).slice(0, 8);
  }

  // ---- transcript items
  push(item) { this.lines.push(item); this.render(); }
  pushText(text, opts = {}) {
    const dot = opts.dot ?? '●';
    const col = opts.dotColour;
    let at = null, kept = null; // drawn every frame: laid out once per width
    this.push({ render: cols => {
      if (cols === at) return kept;
      const w = (opts.md ? md : wrap)(text, cols - 2);
      at = cols;
      return kept = ['', ...w.map((l, i) => (i === 0 ? (col ? fg(col, dot) : dot) + ' ' : '  ') + (opts.dim ? fg(C.dim, l) : l))];
    }, reply: opts.reply, tool: opts.tool, key: opts.key });
  }
  // The reply being written (src/stream.js), drawn under the committed items until the
  // finished message takes its place.
  liveText(s) {
    if (!this.live) {
      const text = new LiveText();
      let at = null, kept = null;
      this.live = { text, render: cols => {
        const ls = text.lines(cols - 2);
        if (ls !== at) { at = ls; kept = ['', ...(ls.length ? ls : ['']).map((l, i) => (i ? '  ' : l ? '● ' : '●') + l)]; }
        return kept;
      } };
    }
    this.live.text.add(s);
    this._liveTimer ||= setTimeout(() => { this._liveTimer = null; this.live?.text.refresh(); this.render(); }, this.live.text.due());
  }
  // The engine sends what was written before an interruption as a message; were it
  // not to, the text still stays.
  keepLive() {
    const l = this.live; this.live = null;
    if (l?.text.text.trim()) this.pushText(l.text.text.trim(), { md: true, reply: true, key: l });
  }
  pushUser(text) {
    this.push({ render: cols => ['', ...wrap(text, cols - 2).map((l, i) => {
      const s = (i === 0 ? fg(C.dim, '❯') + ' ' : '  ') + fg(C.userFg, l);
      return bg(C.userBg, s + ' '.repeat(Math.max(0, cols - width(s))));
    })], prompt: text.startsWith('/') ? undefined : text });
  }
  addLaunch(b) {
    (this.launchIds ||= new Set()).add(b.id);
    if (!this.launchGroup || this.launchGroup.turn !== this.turnStart) {
      const g = { turn: this.turnStart, names: [] };
      this.launchGroup = g;
      this.push({ tool: true, render: () => ['', `● ${g.names.length} background agent${g.names.length > 1 ? 's' : ''} launched ${fg(C.dim, '(↓ to manage)')}`,
        ...g.names.map((n, i) => '   ' + fg(C.dim, i === g.names.length - 1 ? '└' : '├') + ' ' + n)] });
    }
    this.launchGroup.names.push(b.input.description || 'agent');
    this.render();
  }
  // `full`: what ctrl+o shows; given, the row outside it is cut (src/results.js).
  pushResult(text, colour = C.dim, full = null) {
    let at = '', kept = null; // drawn every frame: laid out once per width
    this.push({ render: (cols, verbose) => {
      const key = cols + (verbose ? 'v' : '');
      if (key !== at) { at = key; kept = resultRows(verbose ? full ?? text : text, cols, colour, full !== null && !verbose); }
      return kept;
    } });
  }
  // What a tool_result says, under its title.
  pushOutcome(b, result) {
    const res = readResult(b), item = this.toolItems.get(b.tool_use_id);
    const planned = item?.plan && !res.error && !res.stopped;
    const edit = !planned && editResult(this.toolBlocks.get(b.tool_use_id), b, res, result, this.cwd);
    if (edit) { if (item) item.state = edit.state; return this.push({ tool: true, render: edit.render }); }
    if (item) { item.stopped = res.stopped; item.untitled = res.untitled; }
    if (planned) return this.push({ tool: true, render: (cols, verbose) => (verbose ? resultRows(res.full, cols, C.dim) : planPreview()) });
    this.pushResult(res.text, res.error ? C.red : C.dim, res.full);
  }
  pushTool(b) {
    const item = { tool: true, plan: isPlanFile(b), render: (cols, verbose) => {
      if (item.untitled) return [];
      if (item.plan) return planTitle();
      if (item.stopped && b.name === 'Bash' && !verbose) return stoppedRows(b.input?.command ?? '', item.stopped, cols);
      const edit = isEdit(b);
      return ['', ...wrap(edit ? editTitle(b, this.cwd, verbose, cols - 2) : toolTitle(b, verbose), cols - 2).map((l, i) => (i === 0 ? fg(edit ? editDot(item.state) : C.green, '●') + ' ' : '  ') + l)];
    } };
    this.toolItems.set(b.id, item);
    this.push(item);
  }

  // ---- engine
  start() {
    this.busy = false;
    this.asks = []; this.openAsk = null;
    if (this.prompt?.opened) this.closed(this.prompt); // of the engine before (/clear)
    // -c: the most recent conversation here, by id, so the engine resumes the one
    // whose transcript is drawn below.
    let continueSession = this.opts.continueSession;
    if (continueSession && !this.sessionId) {
      const last = S.listSessions(this.cwd, 1)[0];
      if (last) { this.sessionId = last.id; continueSession = false; }
    }
    this._lastUsage = null; this.drawn.clear(); this.live = null; this.said = [];
    if (this.sessionId) this.replay(this.sessionId);
    // One that was closed (/clear, a plan carried out afresh) may still have something to say.
    const current = f => x => { if (this.engine === engine) f(x); };
    const engine = this.engine = startEngine({
      cwd: this.cwd, resume: this.sessionId || undefined, continueSession,
      permissionMode: this.permissionMode, model: this.opts.model,
      pass: this.opts.pass,
      canUseTool: (name, input, o) => this.askPermission(name, input, o),
      onMessage: current(m => this.onMessage(m)), onPrompt: id => this.status.prompted(id),
      onExit: current(e => { if (e && !this.exiting) this.pushText(`Engine error: ${e.message}`, { dotColour: C.red }); this.busy = false; this.render(); }),
    });
    this.status.start(this.engine.q, this._lastUsage);
    this.engine.q.initializationResult?.().then(r => {
      const m = r.models?.find(x => x.value === this.model || x.value === 'default') || r.models?.[0];
      this.modelName = shortName(m) || this.modelName; this.defaultModelId = r.models?.find(x => x.value === 'default')?.resolvedModel;
      this.models = r.models;
      this.billing = r.account?.apiKeySource || r.account?.tokenSource ? (process.env.ANTHROPIC_API_KEY ? 'API Usage Billing' : (r.account?.subscriptionType || '')) : '';
      this.render();
    }).catch(() => {});
    this.engine.q.supportedCommands?.().then(cmds => {
      const seen = new Set(LOCAL_CMDS.map(c => c.name));
      for (const c of cmds) if (!seen.has('/' + c.name)) this.commands.push({ name: '/' + c.name, description: c.description });
      this.commands.sort((a, b) => a.name.localeCompare(b.name));
    }).catch(() => {});
  }
  // The resumed conversation, drawn as Claude Code does on --resume / --continue.
  replay(id) {
    const entries = S.readJsonl(S.transcriptPath(this.cwd, id)), steps = replaySteps(entries);
    this._lastUsage = lastUsage(entries);
    const render = this.render;
    this.render = () => {}; this._replaying = true;
    try {
      for (const st of steps) {
        if (st.kind === 'compact') { this.lines = []; this.pushText('Conversation compacted · ctrl+o for history', { dot: '✻', dim: true }); }
        else if (st.kind === 'user') this.pushUser(st.text);
        else if (st.kind === 'command') this.pushCommand(st.text);
        else if (st.kind === 'agentend') { const { text, ...opts } = endLine(st.end); this.pushText(text, opts); }
        else if (st.kind === 'turn') {
          const at = new Date(st.at || Date.now());
          const hhmm = `${String(at.getHours()).padStart(2, '0')}:${String(at.getMinutes()).padStart(2, '0')}`;
          const summary = `✻ Crunched for ${fmtDuration(Math.round(st.ms / 1000) * 1000)} · done ${hhmm}`;
          this.push({ render: () => ['', fg(C.dim, summary)] });
        }
        else this.onMessage(st.message);
      }
    } finally { this.render = render; this._replaying = false; }
  }
  onMessage(m) {
    if (process.env.CLAUDE_TUI_DEBUG) fs.appendFileSync(process.env.CLAUDE_TUI_DEBUG, `MSG ${m.type}/${m.subtype || ''} ${m.type === 'system' ? JSON.stringify(m).slice(0, 300) : ''}\n`);
    if (m.session_id && !this.sessionId) this.sessionId = m.session_id;
    if (m.session_id) this.sessionId = m.session_id;
    // After a compaction the engine sends the messages it kept once more.
    if (m.uuid && (m.type === 'assistant' || m.type === 'user')) { if (this.drawn.has(m.uuid)) return; this.drawn.add(m.uuid); }
    if (!this._replaying) this.status.message(m);
    switch (m.type) {
      case 'system': return this.onSystem(m);
      case 'stream_event': {
        if (m.parent_tool_use_id) return;
        const ev = m.event;
        if (ev.type === 'message_start' || ev.type === 'content_block_start') this.live = null; // also a request sent again
        if (ev.type === 'message_start' && !this.busy) this.beginTurn(this.waitStart); // a turn nobody typed (an agent finished)
        if (ev.type === 'message_delta' && ev.usage) this.turnTokens += ev.usage.output_tokens || 0;
        if (ev.type === 'content_block_delta' && ev.delta?.type === 'text_delta') { this.turnTokens += Math.ceil(ev.delta.text.length / 4); return this.liveText(ev.delta.text); }
        return this.render();
      }
      case 'assistant': {
        // Subagent messages (forwardSubagentText): their usage gives the row's
        // token count the way Claude Code computes it (task_progress total_tokens).
        if (m.agent_id && this.agents.has(m.agent_id) && m.message?.usage) { this.agents.get(m.agent_id).tokens = usageTotal(m.message.usage); this.render(); }
        if (m.parent_tool_use_id) return;
        this.workflows.turn();
        for (const b of m.message.content || []) {
          if (b.type === 'text' && b.text.trim()) {
            const key = this.live; this.live = null;
            this.pushText(b.text.trim(), { md: true, reply: true, key });
            if (key && this.liveThread()) this.said.push({ uuid: m.uuid, at: Date.now(), item: this.lines.at(-1) });
          }
          else if (b.type === 'tool_use' && (b.name === 'Agent' || b.name === 'Task') && b.input?.run_in_background) this.addLaunch(b);
          else if (b.type === 'tool_use' && b.name === 'Workflow') { this.toolBlocks.set(b.id, b); this.workflows.title(b); }
          else if (isAsk(b)) rememberAsk(b); // the prompt shows it, then its answers
          else if (isPlanExit(b)) rememberPlan(b);
          else if (b.type === 'tool_use') { this.toolBlocks.set(b.id, b); this.pushTool(b); }
        }
        return;
      }
      case 'user': {
        if (m.parent_tool_use_id) return;
        const c = m.message?.content;
        if (Array.isArray(c)) for (const b of c) if (b.type === 'tool_result' && !this.launchIds?.has(b.tool_use_id)) {
          const ask = askLines(b, m.tool_use_result);
          if (ask) { this.push({ render: ask, tool: true }); continue; }
          const plan = planLines(b, m.tool_use_result);
          if (plan) {
            this.push({ render: plan, tool: true });
            // Typed with the approval: ours, or the text Claude Code puts beside the result.
            const said = saidWith(b.tool_use_id, c);
            if (said) this.pushUser(said);
            continue;
          }
          if (this.toolBlocks.get(b.tool_use_id)?.name !== 'Workflow' || !this.workflows.result(b)) this.pushOutcome(b, m.tool_use_result);
        } else if (b.type === 'text' && b.text === '[Request interrupted by user]') { this.keepLive(); this.push({ render: () => ['', interruptedRow()] }); }
        return;
      }
      case 'result': {
        const secs = Math.round((this.busy ? Date.now() - this.turnStart : m.duration_ms || 0) / 1000);
        this.busy = false; this.keepLive();
        const declined = !!this.declined && this.declined === this.turnStart;
        this.declined = null;
        const cancelled = this.workflows.wasCancelled(); // its line says so already
        const errors = (m.subtype !== 'success' && m.errors || []).filter(e => !e.startsWith('[ede_diagnostic]')); // the engine's own notes
        if (errors.length && !cancelled && !declined) this.pushText(errors.join('\n'), { dotColour: C.red });
        if (!declined && /^aborted/.test(m.terminal_reason || '')) { this.flushQueued(); return this.render(); } // "Interrupted" stands there already
        const waiting = [...this.agents.values()].filter(a => a.status === 'running').length;
        const done = new Date(); const hhmm = `${String(done.getHours()).padStart(2, '0')}:${String(done.getMinutes()).padStart(2, '0')}`;
        const summary = `✻ Crunched for ${fmtDuration(secs * 1000)} · done ${hhmm}`;
        const wait = waitingFor(waiting, this.workflows.live().length);
        this.waitStart = wait ? this.turnStart : undefined;
        if (wait) this.push({ render: () => ['', wait] });
        else if (!cancelled && !declined && this.turnStart) this.push({ render: () => ['', fg(C.dim, summary)] });
        this.flushQueued();
        return;
      }
    }
  }
  onSystem(m) {
    if (this.workflows.onSystem(m)) return;
    switch (m.subtype) {
      case 'init':
        this.model = m.model; if (m.permissionMode) this.permissionMode = m.permissionMode;
        this.refreshStatusLine(); return this.render();
      case 'status': if (m.permissionMode) this.permissionMode = m.permissionMode; return this.render();
      case 'compact_boundary': return this.pushText('Conversation compacted · ctrl+o for history', { dot: '✻', dim: true });
      case 'local_command_output': return this.pushResult(m.content || '');
      case 'task_started': {
        if (m.ambient || m.skip_transcript) return;
        if (m.task_type && m.task_type !== 'local_agent' && !m.is_backgrounded) return;
        this.agents.set(m.task_id, { id: m.task_id, description: m.description, subagent_type: m.subagent_type, task_type: m.task_type,
          startTime: Date.now(), seq: (this._seq = (this._seq || 0) + 1), tokens: 0, status: 'running', toolUseId: m.tool_use_id });
        return this.render();
      }
      case 'task_progress': {
        const a = this.agents.get(m.task_id); if (!a) return;
        a.tokens = m.usage?.total_tokens ?? a.tokens; return this.render();
      }
      case 'task_updated': {
        const a = this.agents.get(m.task_id); if (!a) return;
        const s = m.patch?.status; if (s && s !== 'running' && s !== 'pending') { a.status = s === 'killed' ? 'stopped' : s; a.endTime ||= Date.now(); }
        return this.render();
      }
      case 'task_notification': {
        const a = this.agents.get(m.task_id); if (!a) return;
        a.status = m.status; a.endTime = a.endTime || Date.now();
        if (m.usage) a.tokens = m.usage.total_tokens;
        const { text, ...opts } = endLine({ status: m.status, name: a.description, summary: m.summary, ms: m.usage?.duration_ms ?? a.endTime - a.startTime });
        this.pushText(text, opts);
        return;
      }
      case 'hook_response': case 'hook_started': return;
    }
  }

  // ---- permission prompts (canUseTool)
  askPermission(name, input, o) {
    return new Promise(resolve => {
      if (name === 'Workflow') return askWorkflow(this, input, o, resolve);
      if (name === 'ExitPlanMode') return askPlan(this, input, o, resolve);
      if (name === 'AskUserQuestion' && Array.isArray(input.questions)) return this.askQuestion(input, resolve, o.signal);
      const edit = isEdit({ name }) ? editPrompt(name, input, this.cwd) : null;
      const opts = [{ label: 'Yes', r: () => ({ behavior: 'allow', updatedInput: input }) }];
      if (o.suggestions?.length && !o.suppressAlwaysAllowRule) {
        const what = name === 'Bash' ? `don't ask again for: ${input.command?.split(' ')[0] ?? ''} commands in ${this.cwd}`
          : ['Write', 'Edit', 'MultiEdit', 'NotebookEdit'].includes(name) ? 'allow all edits during this session (shift+tab)'
          : `don't ask again for ${name}`;
        opts.push({ label: `Yes, ${what}`, off: edit?.partial, r: () => ({ behavior: 'allow', updatedInput: input, updatedPermissions: o.suggestions }) });
      }
      opts.push({ label: 'No', r: () => ({ behavior: 'deny', message: 'The user doesn\'t want to proceed with this tool use. The tool use was rejected.', interrupt: true }) });
      const head = name === 'Bash' ? ['Bash command', '', cols => blockRows(input.command ?? '', cols), cols => blockRows(input.description ?? '', cols, l => fg(C.dim, l))]
        : edit ? edit.head
        : [o.title || name, cols => textRows(truncate(JSON.stringify(input), 200), cols, l => fg(C.dim, l))];
      const question = edit?.question || 'Do you want to proceed?';
      this.openPrompt(head, question, opts, r => resolve(r ?? { behavior: 'deny', message: 'User cancelled', interrupt: true }), o.signal);
    });
  }
  // "Yes, clear context": the plan is carried out in a new conversation, in `mode`.
  implementPlan(plan, mode, said) {
    const from = S.transcriptPath(this.cwd, this.sessionId);
    this.newSession(mode);
    this.push({ render: cols => ['', '', ...planBox(plan, cols, 'Plan to implement')] });
    this.send(`Implement the following plan:\n\n${plan}${said ? `\n\nUser feedback on this plan: ${said}` : ''}\n\nIf you need specific details from before exiting plan mode (like exact code snippets, error messages, or content you generated), read the full transcript at: ${from}`);
  }
  // ask.js: the prompt with the questions, their answers and the review page.
  askQuestion(input, resolve, signal) {
    if (refusal(input)) return resolve({ behavior: 'deny', message: refusal(input) });
    const p = askScreen(input, { held: !!this.editor.text });
    const close = r => {
      p.closed = true;
      if (this.prompt !== p) return;
      this.prompt = null; this._revealed = false;
      if (r) resolve(r);
      this.render();
    };
    p.act = a => {
      if (a?.type === 'submit') close({ behavior: 'allow', updatedInput: askResult(p) });
      else if (a?.type === 'cancel') {
        const typed = askTyped(p);
        this.declined = this.turnStart; // the turn ends here, without its summary line
        close({ behavior: 'deny', message: REJECTED, interrupt: true });
        if (typed) { this.editor.pos = this.editor.text.length; this.editor.insert(typed); }
      } else if (a?.type === 'edit') { a.field.set(editText(a.field.text, (cmd, args) => this.handOver(cmd, args))); a.done(); }
      this.render();
    };
    p.render = cols => {
      const wait = askHeld(p, this.editor.text);
      if (wait > 0 && wait < Infinity) setTimeout(() => this.render(), wait).unref?.();
      return renderAsk(p, cols, { rows: this.out.rows || 24, editor: editorCommand().name });
    };
    p.note = cols => this.drafts.line(cols); p.stashed = () => this.drafts.stash;
    p.opened = () => { p.held = !!this.editor.text; p.free = 0; };
    signal?.addEventListener?.('abort', () => close());
    this.ask(p, signal);
  }
  // False: the key is not the question's (a draft is still in the input, see askHeld).
  onAskKey(k) {
    const p = this.prompt;
    if (k.ctrl && k.name === 'o') { this.transcriptMode = true; this.scroll = 0; this.render(); return true; }
    if (this.fullscreen) {
      if (this.scrollKey(k)) { this.render(); return true; }
      // An answer typed while the question is scrolled out of place only shows it.
      if (this.scroll > 0 && (k.name === 'return' || /^[1-9]$/.test(k.seq || ''))) { this.scroll = 0; this._revealed = true; this.render(); return true; }
    }
    if (p.held && k.name !== 'escape' && !(k.ctrl && k.name === 'c')) {
      return false;
    }
    if (p.held) p.act({ type: 'cancel' });
    else p.act(askKey(p, k));
    if (p.again) setTimeout(() => this.render(), 810).unref?.();
    return true;
  }
  // `picker`: a list of its own (/resume), not a question about the chat above it.
  openPrompt(head, question, options, done, signal, picker = false) {
    const self = this;
    const p = { sel: 0, options, picker, done: v => { self.closed(p); self._revealed = false; done(v); self.render(); }, refuse: () => p.done(null),
      render(cols) {
        const l = [fg(C.border, '─'.repeat(cols)), ...headRows(head, cols), ...textRows(question, cols)];
        options.forEach((op, i) => l.push(...optionRows(i + 1, op.label, !p.held && i === p.sel, cols, picker).map(r => (op.off && (p.held || i !== p.sel) ? fg(C.dim, r) : r))));
        p.gap = l.length;
        if (p.held) return [...l, ...heldRows(self, p, cols)];
        const over = picker ? 0 : l.length + 2 - (self.out.rows || 24);
        l.push(over > 0 ? moreAbove(over) : '', ' ' + (!armed(p) && options.some(o => o.off) ? fg(220, 'One-time Yes only: places not shown') + fg(C.dim, ' · ') : '') + fg(C.dim, armed(p) ? AGAIN : 'esc to cancel'));
        return l;
      } };
    this.ask(p, signal);
  }
  // `p` is answered or called off: it leaves the screen.
  closed(p) {
    p.closed = true;
    if (this.prompt === p) this.prompt = null;
  }
  // One prompt at a time: one that comes while another, or a screen such as /workflows,
  // is open waits until that is closed, as in Claude Code.
  ask(p, signal) {
    signal?.addEventListener?.('abort', () => {
      this.asks = this.asks.filter(x => x !== p);
      this.closed(p);
      this.render();
    });
    if (!p.ask && !p.picker && !p.planMode) hold(this, p); // those two hold themselves
    if (this.prompt) this.asks.push(p); else this.prompt = p;
    this.render();
  }
  nextAsk() {
    // The input still works under a prompt with a draft in it, so a screen (/model, the
    // workflows) can be opened over one: the prompt then waits for that too.
    const q = this.openAsk;
    if (q && this.prompt && this.prompt !== q && !q.closed) this.asks.unshift(q);
    if (!this.prompt && this.asks?.length) { this.prompt = this.asks.shift(); this.prompt.opened?.(); this.prompt.shown = null; }
    this.openAsk = this.prompt?.opened ? this.prompt : null;
  }

  newSession(mode = this.permissionMode) {
    this.permissionMode = mode;
    this.engine.close(); this.lines = []; this.agents.clear(); this.workflows.reset(); this.tabs = new Tabs(); this.route = new Route(); this.sessionId = null; this.opts.continueSession = false; this.start();
  }

  // ---- input submission
  submit() {
    // What cannot be seen is taken out first; a command, or a text that read differently
    // because of it, is shown once more before it is sent.
    const { text: raw, removed, reorders } = visible(this.editor.text);
    if (removed) {
      this.editor.put({ text: raw, pos: raw.length, images: this.editor.images });
      const review = reorders || /^\s*[!/]/.test(raw);
      this.workflows.notice(removedNote(removed, review));
      if (review) return;
    }
    if (!raw.trim()) return;
    this.editor.commit();
    this.scroll = 0; // show the message just sent and its reply
    const t = raw.trim();
    if (t === '/exit' || t === '/quit') return this.exit();
    if (t === '/clear') { this.newSession(); return this.render(); }
    if (t === '/resume') return this.resumePicker();
    if (t === '/model') return this.modelPicker();
    if (t === '/workflows') return this.workflows.open();
    if (t === '/config' || t === '/settings') return this.configPanel();
    if (t === '/help') { this.pushUser(t); this.pushResult(this.commands.map(c => `${c.name}  ${c.description || ''}`).join('\n')); return; }
    if (t.startsWith('!')) return this.runBash(t.slice(1).trim());
    this.pushUser(t);
    const ctx = this.pendingBash; this.pendingBash = null; this.engineContext = '';
    const content = this.withImages(ctx ? ctx + '\n' + t : t, t);
    // The tab typed on, recorded for this exact message now: the send may wait in the
    // queue while the user switches tabs (hooks/tabhint.py reads it at the turn's start).
    if (!t.startsWith('/') && this.tabs.sel) {
      const h = promptHash(content);
      this.route.submitted(this.tabs.sel, h);
      this.opts.selSignal?.mark?.(h, this.tabs.sel);
    }
    this.send(content);
  }
  withImages(t, typed) {
    const imgs = this.editor.takeImages(typed);
    if (!imgs.length) return t;
    return [...imgs.map(i => ({ type: 'image', source: { type: 'base64', media_type: i.mime, data: i.data } })), { type: 'text', text: t }];
  }
  send(content, extra) {
    if (this.busy) { (this.queued ||= []).push([content, extra]); this.render(); return; }
    this.workflows.turn();
    this.beginTurn();
    this.engine.send(content, extra);
    this.render();
  }
  // `since`: the turn that ended waiting for its agents goes on, and its time with it.
  beginTurn(since) { this.busy = true; this.waitStart = undefined; this.turnStart = since || Date.now(); this.turnTokens = 0; this.verb = VERBS[Math.floor(Math.random() * VERBS.length)]; }
  flushQueued() { const q = this.queued?.shift(); if (q) this.send(...q); }
  runBash(cmd) {
    this.push({ render: cols => ['', bg(C.userBg, fg(204, '!') + ' ' + truncate(cmd, cols - 3))] });
    const ch = spawn(process.env.SHELL || 'bash', ['-c', cmd], { cwd: this.cwd });
    let out = '', err = '';
    ch.stdout.on('data', d => out += d); ch.stderr.on('data', d => err += d);
    ch.on('close', () => {
      this.pushResult(shellOutput((out + err).trim(), this.sessionId && path.join(S.projectDir(this.cwd), this.sessionId, 'tool-results')));
      // Same envelope Claude Code uses so the model sees the shell turn.
      this.engineContext = (this.engineContext || '') + `<bash-input>${cmd}</bash-input>\n<bash-stdout>${out}</bash-stdout><bash-stderr>${err}</bash-stderr>\n`;
      this.pendingBash = this.engineContext;
    });
  }
  // /model and /config: full-height screens from screens.js (layout from Claude Code 2.1.353 captures).
  // `quiet`: opened with alt+p, over a draft.
  async modelPicker(quiet = false) {
    let models = [];
    try { models = await this.engine.q.supportedModels(); } catch {}
    if (!models.length) return this.pushResult('No models available');
    this.models = models;
    const cur = this.model || 'default';
    const p = modelScreen({ models, current: models.some(m => m.value === cur) ? cur : 'default', effort: this.effort });
    p.onKey = k => {
      const a = modelKey(p, k);
      if (!a) return;
      this.prompt = null;
      if (quiet && a.type === 'cancel') return;
      if (!quiet) this.pushCommand('/model');
      if (a.type === 'cancel') {
        const d = models.find(x => x.value === p.current);
        return this.pushNote(`Kept model as ${fg(C.select, shortName(d) + (p.current === 'default' ? ' (default)' : ''))}`);
      }
      const m = a.model, name = shortName(m);
      const idOf = v => models.find(x => x.value === v)?.resolvedModel || v, same = idOf(p.current) === idOf(m.value) && (!a.effortSet || a.effort === this.effort);
      this.model = m.value === 'default' ? '' : m.value; this.modelName = name;
      this.engine.q.setModel(m.value === 'default' ? undefined : m.value).then(() => this.status.readContext()).catch(() => {});
      if (a.effortSet) { this.effort = a.effort; this.engine.q.applyFlagSettings?.({ effortLevel: a.effort }).catch(() => {}); }
      const done = `Model set to ${m.value === 'default' ? 'Default' : m.value} (${idOf(m.value)}) ${a.type === 'session' ? 'for this session only' : 'and saved as your default for new sessions'}`;
      const quietly = () => (same ? this.drafts.say(done, 3000) : this.push({ render: cols => ['', ...wrap(done, cols - 2).map((l, i) => (i ? '  ' : fg(C.dim, '∷') + ' ') + `\x1b[3m${fg(C.dim, l)}\x1b[23m`)] }));
      if (a.type === 'session') return quiet ? quietly() : this.pushNote(`Set model to ${fg(C.select, name)} for this session only` + (a.effortSet ? ` with ${fg(C.select, a.effort)} effort` : ''));
      try {
        const patch = { model: m.value === 'default' ? null : m.value };
        if (a.effortSet && a.effort !== 'max' && m.resolvedModel) {
          const ms = S.readUserSettings().modelSettings || {};
          patch.modelSettings = { ...ms, [m.resolvedModel]: { ...(ms[m.resolvedModel] || {}), effortLevel: a.effort } };
        }
        S.writeUserSettings(patch);
      } catch {}
      if (quiet) return quietly();
      this.pushNote(`Set model to ${fg(C.select, name)} and saved as your default for new sessions` + (a.effortSet ? ` with ${fg(C.select, a.effort)} effort` : ''));
    };
    p.render = cols => renderModel(p, cols);
    this.prompt = p; this.render();
  }
  configPanel() {
    const p = configScreen({ settings: S.readUserSettings(), global: S.readGlobalConfig(),
      info: { version: this.version, sessionId: this.sessionId, cwd: this.cwd, model: this.model ? this.model : `Default (${this.defaultModelId || 'claude-opus-5-5'})`, usage: this.usage } });
    p.onKey = k => {
      const a = configKey(p, k);
      if (!a) return;
      if (a.type === 'set') { try { (a.global ? S.writeGlobalConfig : S.writeUserSettings)({ [a.key]: a.value }); this.settings = S.loadSettings(this.cwd); } catch {} return; }
      this.prompt = null;
      if (p.changes.length) { this.pushCommand('/config'); for (const c of p.changes) this.pushNote(`Set ${c.label} to ${bold(c.shown)}`); }
    };
    p.render = cols => renderConfig(p, cols);
    this.prompt = p; this.render();
  }
  // Slash-command echo: only "❯ /cmd " carries the user background.
  pushCommand(t) { this.push({ render: () => ['', bg(C.userBg, fg(C.dim, '❯') + ' ' + fg(C.userFg, t) + ' ')] }); }
  // Result line: dim "⎿" gutter, text in the default colour (styled spans allowed).
  pushNote(text) { this.push({ render: () => [fg(C.dim, '  ⎿ \u00a0') + text] }); }
  resumePicker() {
    const sessions = S.listSessions(this.cwd);
    if (!sessions.length) return this.pushResult('No conversations found to resume');
    this.openPrompt(['Resume Session'], 'Pick a conversation:', sessions.map(s => ({ label: `${new Date(s.mtime).toLocaleString()}  ${s.first}`, r: () => s.id })), id => {
      if (!id) return;
      this.engine.close(); this.lines = []; this.agents.clear(); this.workflows.reset(); this.tabs = new Tabs(); this.route = new Route(); this.sessionId = id; this.start();
      this.pushText(`Resumed ${id}`, { dim: true });
    }, undefined, true);
  }

  // ---- status line command from settings
  refreshStatusLine() {
    const sl = this.settings.statusLine;
    if (!sl?.command) return;
    if (this._slRunning) { this._slAgain = true; return; } // what changed meanwhile is shown next
    this._slRunning = true; this._slAgain = false;
    const payload = JSON.stringify(this.status.json({ sessionId: this.sessionId, cwd: this.cwd, model: this.model, version: this.version,
      modelName: id => (id === this.model && this.modelName) || prettyModel(id), settings: this.settings, pass: this.opts.pass }));
    const ch = spawn('sh', ['-c', sl.command], { cwd: this.cwd, stdio: ['pipe', 'pipe', 'ignore'] });
    let out = '';
    ch.stdout.on('data', d => out += d);
    ch.on('close', () => { this._slRunning = false; this.statusLine = out.replace(/\n$/, '').split('\n').filter((l, i, a) => l !== '' || a.length > 1); this.render(); if (this._slAgain) this.refreshStatusLine(); });
    ch.on('error', () => { this._slRunning = false; });
    ch.stdin.on('error', () => {});
    ch.stdin.end(payload);
  }

  // Agent token counts from the subagent transcript the CLI writes: the last
  // assistant usage, same formula as task_progress total_tokens. Only the bytes
  // appended since the last poll are read (src/jsonl.js).
  pollAgentTokens() {
    if (!this.sessionId) return Promise.resolve();
    const runs = [];
    for (const a of this.agents.values()) {
      if (a.status !== 'running') continue;
      const f = S.findAgentTranscript(this.cwd, this.sessionId, a.id);
      if (!f) continue;
      const t = tail(f, chatEntry);
      runs.push(t.update().then(() => {
        for (let i = t.entries.length - 1; i >= 0; i--) {
          const e = t.entries[i];
          if (e.type === 'assistant' && e.message?.usage) { a.tokens = Math.max(a.tokens || 0, usageTotal(e.message.usage)); break; }
        }
      }));
    }
    return Promise.all(runs);
  }
  // ---- thread tabs
  pollThreads() { this.threadModel.poll(this.sessionId); }
  // Thread N's chat. Rendering never reads a transcript: it draws the view last
  // built for tab N and, at most every 0.5s (or at once when the model, the tab or
  // the width changed), asks for a rebuild, which reads only appended bytes
  // asynchronously and redraws when done (rebuildThread).
  threadBody(cols) {
    const n = this.tabs.sel, v = this.tabs.view, c = this._threadCache.get(n);
    const now = Date.now();
    const stale = !c || c.cols !== cols || c.view !== v;
    if (stale || now - (this._threadChecked || 0) >= 500) { this._threadChecked = now; this.rebuildThread(n, cols, v); }
    return c || { cols, lines: ['', fg(C.dim, `  Loading thread ${n}…`)], marks: [] };
  }
  rebuildThread(n, cols, v) {
    if (this._threadBuild) { this._threadAgain = true; return this._threadBuild; }
    this._threadBuild = (async () => {
      const t = v?.threads?.[String(n)] || {};
      const files = [v?.transcript, ...(t.agents || []).map(a => a.transcript)].filter(Boolean);
      const tails = files.map(f => tail(f, chatEntry));
      await Promise.all(tails.map(x => x.update()));
      const sig = tails.map(x => `${x.file}:${x.version}`).join('|');
      const c = this._threadCache.get(n);
      if (c && c.cols === cols && c.view === v && c.sig === sig) return;
      const had = new Set(v?.transcript ? tail(v.transcript, chatEntry).entries.slice(-50).map(e => e.uuid) : []);
      const marks = [];
      const lines = await threadLinesAsync(v, n, cols, f => tail(f, chatEntry).entries, 8, marks); // yields to input
      this._threadCache.set(n, { cols, view: v, sig, lines, marks });
      this.said = this.said.filter(x => !had.has(x.uuid));
      if (this.tabs.sel === n) this.render();
    })().catch(() => {}).finally(() => {
      this._threadBuild = null;
      if (this._threadAgain) { this._threadAgain = false; this._threadChecked = 0; if (this.tabs.sel) this.render(); }
    });
    return this._threadBuild;
  }
  // Whether the turn under way is the shown thread's. Until the model has the turn, no.
  liveThread() {
    const t = this.tabs.sel && this.tabs.view?.turns?.at(-1);
    return !!t && t.thread === this.tabs.sel && t.at * 1000 >= this.turnStart - 2000;
  }
  // What goes under a thread's rows, which come from the transcript: the reply being
  // written, after the finished ones the transcript view does not have yet.
  threadLive(cols) {
    if (!this.liveThread()) return [];
    const now = Date.now();
    this.said = this.said.filter(x => now - x.at < 3000);
    return [...this.said.map(x => x.item), ...(this.live ? [this.live] : [])].flatMap(x => x.render(cols));
  }
  // ---- rendering
  header(cols) {
    return [` ▐▛███▛█   ${bold('Claude Code')} ${fg(C.dim, 'v' + this.version)}`, `▝▜██████▀  ${fg(C.dim, [(this.modelName || prettyModel(this.model)) + (this.effort ? ` with ${this.effort} effort` : ''), this.billing].filter(Boolean).join(' · '))}`, ` ▝▝   ▝▝   ${fg(C.dim, this.cwd)}`];
  }
  spinnerLines(now) {
    if (!this.busy || this.prompt?.key || this.prompt?.planMode) return []; // none over a workflow's or a plan's prompt
    if (this.prompt?.ask) return ['']; // none while a question is open, only the blank row above it
    // Growing text is sign enough of work: Claude Code leaves the rows empty.
    if (this.live?.text.quiet && !this.transcriptMode && (!this.tabs.sel || this.liveThread())) return ['', ''];
    const f = SPIN[Math.floor(now / 120) % SPIN.length];
    const el = fmtDuration(now - this.turnStart);
    return ['', fg(C.spinner, `${f} ${this.verb}… `) + fg(C.dim, `(${el} · ↓ ${fmtTokens(this.turnTokens)} tokens)`), ''];
  }
  // The agent's transcript as last read; a read of its appended bytes is started
  // (at most one at a time, src/jsonl.js) and redraws when it brings anything new.
  agentView(cols, now) {
    const a = this.agents.get(this.viewing);
    if (this.sessionId && !a.transcript) a.transcript = S.findAgentTranscript(this.cwd, this.sessionId, a.id);
    const t = a.transcript ? tail(a.transcript, chatEntry) : null;
    if (t && !t.running) t.update().then(changed => { if (changed && this.viewing === a.id) this.render(); });
    const out = [];
    for (const e of t ? t.entries : []) {
      const c = e.message?.content, edits = editBlocks(e, this.cwd);
      for (const x of edits) if (!x.title) out.push(...x.lines(cols));
      if (e.type === 'user' && (typeof c === 'string' || c?.some?.(b => b.type === 'text'))) {
        const t = typeof c === 'string' ? c : c.filter(b => b.type === 'text').map(b => b.text).join('\n');
        if (t === '[Request interrupted by user]') { out.push('', INTERRUPTED); continue; }
        out.push('', fg(C.dim, '›') + ' ' + fg(C.dim, 'From main'), bg(C.userBg, fg(C.dim, '❯') + ' ' + fg(C.userFg, truncate(t, cols - 2))));
      } else if (e.type === 'assistant') for (const b of c || []) {
        if (b.type === 'text' && b.text.trim()) out.push('', ...mdKept(b, b.text.trim(), cols - 2).map((l, i) => (i ? '  ' : '● ') + l));
        if (b.type === 'tool_use') out.push(...(edits.find(x => x.title === b)?.lines(cols) || ['', fg(C.green, '●') + ' ' + toolTitle(b)]));
      }
    }
    if (!out.length) out.push('', fg(C.dim, '›') + ' ' + fg(C.dim, 'From main'), bg(C.userBg, fg(C.dim, '❯') + ' ' + fg(C.userFg, a.description)));
    if (a.status === 'running') out.push('', fg(C.spinner, `${SPIN[Math.floor(now / 120) % SPIN.length]} ${this.verb}… `) + fg(C.dim, `(${fmtDuration(now - a.startTime)} · ↓ ${fmtTokens(a.tokens)} tokens)`), '');
    else out.push(...(a.status === 'stopped' && out.at(-1) !== INTERRUPTED ? ['', INTERRUPTED] : []), '');
    return out;
  }
  // The main chat's rows, with a mark { row, n, key, prompt } per item. While the view
  // is away from the bottom, a divider stands above what came since (Claude Code's).
  chatRows(cols, body, marks, verbose) {
    const at = !verbose && this.fullscreen && (this.scroll > 0 || this._revealed) && this.seen < this.lines.length ? this.seen : -1;
    this.lines.forEach((it, i) => {
      if (i === at) {
        const t = ` ${newMessages(this.unseen())} `, left = Math.floor((cols - t.length) / 2);
        body.push('', fg(C.dim, '─'.repeat(Math.max(0, left)) + t + '─'.repeat(Math.max(0, cols - left - t.length))));
      }
      const ls = it.render(cols, verbose);
      marks.push({ row: body.length, n: ls.length, key: it.key || it, prompt: it.prompt });
      for (const l of ls) body.push(l);
    });
    if (this.live && !verbose) { // the detailed transcript has finished messages only
      const ls = this.live.render(cols);
      marks.push({ row: body.length, n: ls.length, key: this.live });
      for (const l of ls) body.push(l);
    }
  }
  // Messages since the view left the bottom, counted as Claude Code does: a run of
  // Claude's replies is one, tool calls alone are none, and anything at all is at least 1.
  unseen() {
    const items = this.lines.slice(this.seen);
    let n = 0, run = false;
    for (const it of items) { if (it.tool) continue; if (it.reply && !run) n++; run = !!it.reply; }
    return items.length ? Math.max(1, n) : 0;
  }
  // { body, foot, marks, width }: the scrolled rows, the fixed rows under them, where
  // each item starts in body, and the width body was laid out at (a thread tab shows
  // its old layout until the rebuild for a new width is done).
  frame(cols, rows, now = Date.now()) {
    const body = this.header(cols), marks = [];
    if (this.search) { this.chatRows(cols, body, marks); return { body, foot: this.searchFooter(cols, rows), marks, width: cols }; }
    if (this.transcriptMode) {
      this.chatRows(cols, body, marks, true); body.push(...this.spinnerLines(now));
      const wait = this.prompt?.ask || this.prompt?.planMode ? '  dialog waiting' : '', left = (wait ? ' · ' : '  ') + 'Showing detailed transcript · ctrl+o to toggle · ↑/↓ to scroll · v to open in code · ? for shortcuts';
      const gap = cols - width(wait + left) - 'verbose'.length - 1; // no room: left out, as in Claude Code
      const hint = (wait && fg(C.select, wait)) + fg(C.dim, left) + (gap > 0 ? ' '.repeat(gap) + fg(C.dim, 'verbose') : '');
      const foot = this.shortcuts ? TRANSCRIPT_SHORTCUTS.map(l => fg(C.dim, '  ' + l)) : [hint];
      return { body, foot: [fg(C.border, '─'.repeat(cols)), ...foot], marks, width: cols };
    }
    const at = {}, foot = footer(this.st, cols, now, at);
    let laid = cols;
    if (this.viewing !== 'main' && this.agents.has(this.viewing)) body.push('', ...this.agentView(cols, now));
    else if (this.tabs.sel) {
      const t = this.threadBody(cols), top = body.length;
      laid = t.cols;
      for (const l of t.lines) body.push(l);
      for (const m of t.marks) marks.push({ ...m, row: m.row + top });
      for (const l of this.threadLive(cols)) body.push(l);
      body.push(...this.route.lines(this.tabs.sel).map(l => fg(C.yellow, l)), ...this.spinnerLines(now));
    } else { this.chatRows(cols, body, marks); body.push(...this.spinnerLines(now)); }
    if (!this.busy && this.viewing === 'main') body.push('');
    return { body, foot, marks, width: laid, at };
  }
  render() {
    if (this._rq) return;
    this._rq = setImmediate(() => { this._rq = null; this.draw(); });
  }
  draw() {
    this.opts.signal?.publish(leftState(this));
    const cols = this.out.columns || 80, rows = this.out.rows || 24;
    this.nextAsk();
    if (this.prompt) this.prompt.rows = rows;
    if (!this.prompt?.ask && !this.prompt?.planMode) holding(this, this.prompt);
    if (this.prompt?.opened && !this.prompt.held) this.prompt.shown ??= Date.now();
    this.editor.width = inputWidth(cols);
    settle(this);
    this.opts.selSignal?.publish(String(this.tabs.sel));
    if (this.sessionId) this.opts.sessionSignal?.publish(this.sessionId);
    this.opts.shown?.set(this.sessionId, this.tabs.sel);
    // Another conversation in place of the one drawn (/clear, /resume, a compacted
    // replay: any new this.lines) is not growth of it. It opens at its bottom.
    if (this._drawn && this._drawn.lines !== this.lines) { this._drawn = null; this.scroll = 0; this._revealed = false; }
    const { body, foot: rowsBelow, marks, width: laid, at } = marking(() => this.frame(cols, rows)); // select.js reads the marks
    let foot = rowsBelow;
    const clip = l => pinned(fit(unmark(l), cols));
    // Mouse reporting all through fullscreen: the alternate screen has no scrollback,
    // so without it neither the terminal nor tmux has anything to scroll. The price
    // is that a plain drag no longer selects text in the terminal: src/select.js does it.
    // Inline mode leaves the mouse and the scrollback to the terminal.
    const mouse = !!(this.fullscreen && !this.opts.noMouse);
    if (mouse !== !!this._mouse) { this.out.write(mouse ? '\x1b[?1000h\x1b[?1006h\x1b[?1003h' : '\x1b[?1000l\x1b[?1006l\x1b[?1003l'); this._mouse = mouse; }
    if (this.fullscreen) {
      const main = !this.search && !this.transcriptMode;
      let askRows = 0;
      const question = main && this.prompt && !this.prompt.onKey && !this.prompt.picker;
      if (question) {
        // A question is part of what scrolls, at the end of the chat.
        while (body.length < rows - foot.length) body.push('');
        const { gap } = this.prompt, over = foot.length - rows;
        if (gap && over > 0) foot[gap] = moreAbove(over);
        for (const l of foot) body.push(l);
        askRows = foot.length;
        foot = [];
      } else if (!this.prompt || !main) {
        // One blank row always stands between the scrolled rows and the footer.
        if (body.at(-1) === '') body.pop();
        foot = [this.workflows?.noticeLine(cols) || '', ...foot];
      }
      const avail = Math.max(1, rows - foot.length);
      // Where the footer's own lines (rowsBelow) are, for the mouse.
      const above = foot.length - rowsBelow.length;
      this.footAt = { at: question ? null : at, top: avail + above + 1, cols };
      hover(this, foot, above);
      select.notice(this, foot, cols);
      if (foot[0] === '' && main && !this.prompt) foot[0] = this.drafts.line(cols);
      const maxScroll = Math.max(0, body.length - avail);
      const start = this.place({ marks, maxScroll, laid, view: [this.tabs.sel, this.viewing, this.transcriptMode].join() });
      this.avail = avail;
      if (this.scroll > 0) this._revealed = false;
      else if (!this._revealed) this.seen = this.lines.length;
      const shown = body.slice(start, start + avail);
      while (shown.length < avail) shown.push('');
      if (main && this.prompt?.planMode && this.prompt.view && this.prompt.whole) shown[0] = ''; // of the two rows above a plan the last shows
      this.scrollMarks(shown, { cols, start, marks, question });
      this.askTop = question && this.prompt.ask ? body.length - askRows - start : null;
      const screen = [...shown, ...foot].slice(0, rows);
      select.draw(this, screen, { body, foot, marks, start, avail, cols, stuck: this.stuck, scrolls: this.wheelScrolls(),
        chat: [this.tabs.sel, this.viewing, cols].join(), view: [this.transcriptMode, !!this.search].join() });
      let s = '\x1b[?2026h\x1b[H';
      screen.forEach((l, i) => { if (this._prev?.[i] !== l) s += `\x1b[${i + 1};1H\x1b[2K` + clip(l); });
      this.out.write(s + '\x1b[?2026l');
      this._prev = screen;
    } else {
      // Inline mode: committed transcript goes to scrollback once; live region redrawn.
      const committedCount = this.viewing === 'main' && !this.tabs.sel ? body.length - this.spinnerLines(Date.now()).length - (this.live ? this.live.render(cols).length : 0) - (this.busy ? 0 : 1) : 0;
      // Narrowed since the last draw: the terminal has folded the old rows onto more.
      if (cols < this._liveCols) this.liveHeight = this._live.slice(0, -1).reduce((n, l) => n + Math.max(1, Math.ceil(width(l) / cols)), 0);
      let s = this.liveHeight ? `\x1b[${this.liveHeight}F\x1b[J` : '\x1b[1G\x1b[J';
      if (this.printed > committedCount) this.printed = committedCount;
      for (const l of body.slice(this.printed, committedCount)) s += clip(l) + '\n';
      this.printed = committedCount;
      if (!this.busy && !this.prompt && body.at(-1) === '') body[body.length - 1] = this.drafts?.line(cols) || '';
      const live = [...body.slice(committedCount), ...foot].slice(-(rows - 1));
      s += live.map(clip).join('\n');
      this.liveHeight = live.length - 1; this._live = live.map(clip); this._liveCols = cols;
      this.out.write(s + '\x1b[1G');
      if (this.liveHeight === 0) this.liveHeight = 0;
    }
  }

  // The first row shown. this.scroll counts rows from the bottom: at 0 the view follows
  // the output; above it, the text at the top stays where it is whatever changes below
  // or around it (more output, a taller footer, a new width), as in Claude Code: the
  // item at the top is found again, and the row within it in proportion if a new width
  // changed its height (a reply being written grows at its end). The top is the row under
  // the prompt scrollMarks draws over the first one.
  place({ marks, maxScroll, laid, view }) {
    const was = this._drawn;
    if (this.scroll > 0 && was?.view === view) {
      const lead = was.lead || 0, held = was.start + lead;
      const m = was.marks.findLast(x => x.row <= held);
      const now = m && held < m.row + m.n ? marks.find(x => x.key === m.key) : null;
      let top = was.laid === laid ? was.start : null;
      if (now) top = now.row - lead + (now.n === m.n || was.laid === laid ? Math.min(held - m.row, now.n) : Math.round((held - m.row) * now.n / m.n));
      if (top !== null) this.scroll = maxScroll - top + this.scroll - was.scroll;
    }
    this.scroll = Math.max(0, Math.min(this.scroll, maxScroll));
    const start = maxScroll - this.scroll;
    this._drawn = { lines: this.lines, view, laid, marks, start, scroll: this.scroll };
    return start;
  }
  // Scrolled up in the chat or a thread tab, Claude Code draws over the first row the
  // prompt that row belongs to, and over the last one the way back to the bottom. Both
  // can be clicked (this.clicks, see onMouse).
  scrollMarks(shown, { cols, start, marks, question }) {
    this.clicks = []; this.stuck = false; // whether a prompt stands over the first row
    if (!this.scroll || this.transcriptMode || this.viewing !== 'main') return;
    const p = marks.findLast(m => m.prompt && m.row + 1 <= start); // the row after its blank one
    if (p) {
      this._drawn.lead = 1;
      const row = p.row + 1;
      if (this.stuck = row < start) shown[0] = bg(C.userBg, fg(C.userFg, padEnd('❯ ' + truncate(p.prompt.replace(/\s+/g, ' ').trim(), cols - 2).replace('\x1b[0m', ''), cols)));
      this.clicks.push({ y: 1, x0: 1, x1: cols, go: () => { this.scroll += start - row; } });
    }
    if (this.selection) return; // Claude Code has no label then
    const n = this.tabs.sel ? 0 : this.unseen();
    const t = ` ${question ? 'Waiting for your answer' : n ? newMessages(n) : 'Jump to bottom'} (ctrl+end) ↓ `;
    const x = Math.max(0, Math.round((cols - width(t)) / 2)), y = shown.length;
    shown[y - 1] = overlay(shown[y - 1], x, bg(C.userBg, fg(C.userFg, t)));
    this.clicks.push({ y, x0: x + 1, x1: x + width(t), go: () => { this.scroll = 0; } });
  }
  // ctrl+o then v: write the plain transcript to a temp file and open it in $VISUAL/$EDITOR.
  openTranscriptInEditor() {
    const cols = this.out.columns || 80;
    const text = this.lines.flatMap(it => it.render(cols, true)).map(strip).join('\n') + '\n';
    const file = path.join(os.tmpdir(), `claude-transcript-${process.pid}.txt`);
    fs.writeFileSync(file, text);
    this.runEditor(file);
  }
  // `text` as the user leaves it in $VISUAL/$EDITOR; null when that fails.
  editText(text, name) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'claude-edit-')), file = path.join(dir, name);
    try { fs.writeFileSync(file, text, { mode: 0o600 }); this.runEditor(file); return fs.readFileSync(file, 'utf8'); } catch { return null; } finally { fs.rmSync(dir, { recursive: true, force: true }); }
  }
  runEditor(file) { this.handOver(process.env.VISUAL || process.env.EDITOR || 'vi', [file]); }
  // Run a program on the terminal in place of the tui.
  handOver(cmd, args) {
    if (this.inp.setRawMode) this.inp.setRawMode(false);
    if (this._mouse) { this.out.write('\x1b[?1000l\x1b[?1006l\x1b[?1003l'); this._mouse = false; }
    this.out.write('\x1b[>4m');
    if (this.fullscreen) this.out.write('\x1b[?1049l');
    try { spawnSync(cmd, args, { stdio: 'inherit', shell: false }); } catch {}
    if (this.fullscreen) this.out.write('\x1b[?1049h');
    this.out.write('\x1b[>4;2m');
    if (this.inp.setRawMode) this.inp.setRawMode(true);
    this._prev = null; // the editor drew over the screen: every row is written again
    this.render();
  }

  // ---- ctrl+r history search (Claude Code's "Search prompts" screen)
  openSearch() {
    const all = S.loadHistoryEntries();
    // Prompts submitted this session are in history.jsonl too; newest last.
    this.search = { all, q: '', sel: 0, draft: this.editor.text, scope: 'everywhere' };
    this.render();
  }
  searchMatches() {
    const q = this.search.q.toLowerCase();
    return this.search.all.filter(e => (this.search.scope === 'everywhere' || e.project === this.cwd) && e.display.toLowerCase().includes(q)).reverse(); // newest first
  }
  searchFooter(cols, rows) {
    const m = this.searchMatches(); const sr = this.search;
    const listH = 8, boxW = Math.max(20, cols - 28);
    const shown = m.slice(0, listH).reverse(); // newest at the bottom
    const selIdx = shown.length - 1 - sr.sel;
    const listW = cols - boxW - 2;
    const left = shown.map((e, i) => {
      const lead = i === selIdx ? fg(C.select, '❯') + ' ' : '  ';
      const age = padEnd(ago(e.timestamp), 7);
      const t = truncate(e.display.replace(/\s+/g, ' '), Math.max(4, listW - 13));
      return padEnd('  ' + lead + (i === selIdx ? fg(C.select, age + '  ' + t) : fg(C.dim, age) + '  ' + t), listW);
    });
    while (left.length < listH) left.unshift(' '.repeat(listW));
    const pick = m[sr.sel];
    let prev = pick ? wrap(pick.display, boxW - 4) : [];
    if (prev.length > listH - 2) prev = [...prev.slice(0, listH - 3), fg(C.dim, `… +${prev.length - listH + 3} lines`)];
    const box = [fg(C.dim, '╭' + '─'.repeat(boxW - 2) + '╮')];
    for (let i = 0; i < listH - 2; i++) box.push(fg(C.dim, '│') + ' ' + padEnd(prev[i] || '', boxW - 3) + fg(C.dim, '│'));
    box.push(fg(C.dim, '╰' + '─'.repeat(boxW - 2) + '╯'));
    return [fg(C.border, '─'.repeat(cols)), '  ' + bold('Search prompts') + fg(C.dim, ' · ' + sr.scope),
      ...left.map((l, i) => l + box[i]),
      '  ' + fg(C.dim, '⌕ ') + (sr.q ? sr.q : fg(C.dim, 'Filter history…')),
      '  ' + fg(C.dim, '↑/↓ to navigate · ctrl+s to change scope · enter to use · esc to cancel')];
  }
  onSearchKey(k) {
    const sr = this.search, n = this.searchMatches().length;
    if (k.name === 'escape' || (k.ctrl && k.name === 'c')) this.search = null;
    else if (k.name === 'return') { const e = this.searchMatches()[sr.sel]; this.search = null; if (e) this.editor.set(e.display); }
    else if (k.ctrl && k.name === 's') { sr.scope = sr.scope === 'everywhere' ? 'this project' : 'everywhere'; sr.sel = 0; }
    else if (k.name === 'up' || (k.ctrl && k.name === 'r')) sr.sel = Math.min(Math.max(0, n - 1), sr.sel + 1);
    else if (k.name === 'down') sr.sel = Math.max(0, sr.sel - 1);
    else if (k.name === 'backspace') { sr.q = sr.q.slice(0, -1); sr.sel = 0; }
    else if (k.paste !== undefined) { sr.q += k.paste; sr.sel = 0; }
    else if (k.seq && !k.ctrl && !k.meta && k.seq >= ' ' && k.seq.length === 1) { sr.q += k.seq; sr.sel = 0; }
    this.render();
  }

  // ---- keys
  onKey(k) {
    if (k.mouse) return this.onMouse(k.mouse);
    if (select.key(this, k)) return;
    if (k.ctrl && !k.meta && k.name === 'z') return suspend(this);
    if (this.search) return this.onSearchKey(k);
    this.nextAsk();
    settle(this);
    const tab = matchTabKey(k, this.tabKeys);
    if (tab) return this.onTabKey(tab);
    if (this.transcriptMode) {
      if (this.shortcuts) { this.shortcuts = false; return this.render(); }
      if ((k.ctrl && k.name === 'o') || k.name === 'escape' || (k.ctrl && k.name === 'c') || k.seq === 'q') { this.transcriptMode = false; this.scroll = 0; }
      else if (k.seq === '?') this.shortcuts = true;
      else if (k.seq === 'v') return this.openTranscriptInEditor();
      else this.scrollKey(k, true);
      return this.render();
    }
    // While a draft is in the input the keys are its own (askHeld), but Escape declines.
    // A plan prompt has its own first moment in which nothing approves.
    if (this.prompt?.onKey && (!this.prompt.held || k.name === 'escape')) { this.prompt.onKey(k); return this.render(); }
    if (early(this, this.prompt, k)) return;
    if (this.prompt?.ask ? this.onAskKey(k) : false) return;
    const plan = this.prompt?.planMode; // held, or its onKey had the key: src/plan.js
    const held = !this.prompt?.ask && !plan && holding(this, this.prompt); // a message is half typed: src/hold.js
    if (held && heldKey(this, this.prompt, k)) return;
    if (this.prompt && !this.prompt.ask && !plan && !held) {
      const p = this.prompt;
      if (!p.picker && this.fullscreen) {
        if (this.scrollKey(k)) return this.render();
        // An answer typed while the question is scrolled out of place only shows it.
        if (this.scroll > 0 && (k.name === 'return' || /^[1-9]$/.test(k.seq || ''))) { this.scroll = 0; this._revealed = true; return this.render(); }
      }
      if (p.key) { p.key(k); return this.render(); }
      if (k.name === 'up') p.sel = (p.sel + p.options.length - 1) % p.options.length;
      else if (k.name === 'down' || (k.name === 'tab' && p.picker)) p.sel = (p.sel + 1) % p.options.length;
      // Tab is where the reason for a Yes or a No is typed in Claude Code. There is no field
      // for it yet: a digit after it is part of the reason, not an answer.
      else if (k.name === 'tab') p.reason = p.reason === p.sel ? null : p.sel;
      else if (k.ctrl && k.name === 'c' && !p.picker) { if (twice(this, p)) p.done(null); }
      else if (k.name === 'escape' || (k.ctrl && k.name === 'c')) p.done(null);
      else if (k.name === 'return' || (!k.burst && p.reason !== p.sel && /^[1-9]$/.test(k.seq || ''))) {
        const op = p.options[k.name === 'return' ? p.sel : Number(k.seq) - 1];
        if (op && !op.off) p.done(op.r());
      }
      return this.render();
    }
    if (k.ctrl && k.name === 'c') {
      if (this.busy) { this.engine.q.interrupt().catch(() => {}); return; }
      this.drafts.help = false; this.sugSel = 0;
      return this.drafts.ctrlC() ? this.exit() : this.render();
    }
    if (k.ctrl && k.name === 'd' && !this.editor.text) return this.drafts.again('ctrl+d') ? this.exit() : this.render();
    if (k.ctrl && k.name === 'o') { this.transcriptMode = true; this.scroll = 0; return this.render(); }
    if (k.ctrl && k.name === 'r' && !this.prompt) return this.openSearch();
    if (k.ctrl && k.name === 'x') { this._ctrlX = Date.now(); return; }
    if (k.ctrl && k.name === 'k' && this._ctrlX && Date.now() - this._ctrlX < 1500) {
      this._ctrlX = 0;
      return this.stopAgents();
    }
    if (this.scrollKey(k)) return this.render();
    if (k.shift && k.name === 'tab') {
      const i = MODES.indexOf(this.permissionMode);
      this.permissionMode = MODES[(i + 1) % MODES.length];
      this.engine.q.setPermissionMode(this.permissionMode).catch(() => {});
      this.refreshStatusLine();
      return this.render();
    }
    if (this.focus === 'agents') return this.onAgentKey(k);
    if (this.drafts.key(k)) return this.render();
    const sugs = this.suggestions();
    if (sugs.length && (k.name === 'tab' || (k.name === 'return' && sugs[this.sugSel || 0]))) {
      const pick = sugs[Math.min(this.sugSel || 0, sugs.length - 1)];
      if (pick.name.startsWith('@')) this.editor.replaceToken(pick.name + ' ');
      else if (k.name === 'tab' || this.editor.text !== pick.name) { this.editor.put({ text: pick.name + ' ', pos: pick.name.length + 1, images: this.editor.images }); this.sugSel = 0; return this.render(); }
      else { this.sugSel = 0; this.submit(); this.drafts.sent(); return this.render(); }
      this.sugSel = 0; return this.render();
    }
    if (sugs.length && (k.name === 'up' || k.name === 'down')) { this.sugSel = ((this.sugSel || 0) + (k.name === 'up' ? -1 : 1) + sugs.length) % sugs.length; return this.render(); }
    if (this.vim && this.focus === 'input' && !(k.name === 'escape' && this.vim.mode === 'NORMAL') && this.vim.key(k)) { this.sugSel = 0; return this.render(); }
    if (k.name === 'escape') {
      // In an agent's transcript Escape stops the agent; once it has ended, goes back.
      const a = this.agents.get(this.viewing);
      if (a?.status === 'running') this.stopAgent(a);
      else if (this.viewing !== 'main') this.view('main');
      else if (this.busy) this.engine.q.interrupt().catch(() => {});
      else if (!this.vim) this.drafts.escape();
      return this.render();
    }
    if (k.name === 'down' && this.editor.atLastRow() && !this.editor.browsingHistory() && this.agentOrder().length) {
      // Lands on the row being viewed; viewing main, that is the main position
      // (agentSel -1, see onAgentKey).
      this.focus = 'agents'; this.agentSel = Math.max(this.topRow(), this.agentOrder().indexOf(this.viewing)); return this.render();
    }
    if (k.name === 'return' && !k.shift && !k.meta) {
      if (this.editor.text.endsWith('\\')) { this.editor.backspace(); this.editor.insert('\n'); this.drafts.usedBackslash(); return this.render(); }
      if (this.viewing !== 'main') this.view('main');
      this.sugSel = 0; this.submit(); this.drafts.sent(); return this.render();
    }
    if (k.ctrl && k.name === 'v') { this.editor.pasteImage(); return this.render(); }
    this.sugSel = 0;
    const was = this.editor.text;
    this.editor.key(k); this.drafts.after(k, was);
    this.render();
  }
  // Show the main chat or an agent's transcript, at the bottom.
  view(id) {
    const left = id !== this.viewing && this.agents.get(this.viewing);
    if (left) left.leftAt = Date.now();
    this.viewing = id; this.scroll = 0;
  }
  // ctrl+x ctrl+k, twice within 3 s: every background agent, but no shell and no workflow.
  stopAgents() {
    const live = [...this.agents.values()].filter(a => a.status === 'running' && (a.task_type || 'local_agent') === 'local_agent');
    const sure = Date.now() < (this._killArmed || 0);
    this._killArmed = live.length && !sure ? Date.now() + KILL_MS : 0;
    if (!live.length) return this.workflows.notice('No background agents running');
    if (!sure) return this.workflows.notice('ctrl+x ctrl+k again to stop background agents', KILL_MS);
    this.workflows.notice('');
    for (const a of live) this.engine.q.stopTask(a.id).catch(() => {});
    this.push({ tool: true, render: () => ['', `${fg(211, '∷')} \x1b[3m${fg(211, 'Background agents stopped')}\x1b[0m`] });
  }
  stopAgent(a) { this.engine.q.stopTask(a.id).catch(() => {}); a.status = 'stopped'; a.endTime = Date.now(); }
  // Claude Code's scroll keys: PageUp/PageDown half a page, ctrl+home/ctrl+end the top
  // and the bottom; in the transcript also ctrl+u/d, a whole page on ctrl+b/f and
  // b/space, a line on the arrows, j/k and ctrl+n/p, the ends on g/G and home/end.
  // Any other modifier (ctrl+PageUp, ctrl+alt+Home, shift+Up, alt+k) scrolls nothing.
  scrollKey(k, transcript) {
    const by = this.scrollStep(k, transcript);
    if (by) this.scrollBy(by);
    return !!by;
  }
  scrollStep(k, transcript) {
    if (!this.fullscreen) return 0;
    const page = Math.max(1, (this.avail || 1) - 1), half = Math.max(1, Math.floor(page / 2));
    const name = k.name === ' ' ? 'space' : !k.shift ? k.name : k.seq?.length === 1 ? k.seq : 'shift+' + k.name;
    const is = (...names) => names.includes((k.ctrl ? 'ctrl+' : '') + (k.meta ? 'alt+' : '') + name);
    return is('pageup') ? half : is('pagedown') ? -half : is('ctrl+home') ? Infinity : is('ctrl+end') ? -Infinity
      : !transcript ? 0
      : is('up', 'k', 'ctrl+p') ? 1 : is('down', 'j', 'ctrl+n') ? -1 : is('ctrl+u') ? half : is('ctrl+d') ? -half
      : is('b', 'ctrl+b') ? page : is('space', 'ctrl+f') ? -page : is('g', 'home') ? Infinity : is('G', 'end') ? -Infinity : 0;
  }
  scrollBy(n) {
    this.scroll = Math.max(0, this.scroll + n);
    if (this.scroll === Infinity) this.scroll = this._drawn ? this._drawn.scroll + this._drawn.start : 0;
  }
  // The agent list keeps stock Claude Code's positions: above the first agent is
  // the main position (agentSel -1, stock's "main" row; the tui draws no row for it,
  // the hint reads "main · ↓ agents · ↑ prompt"). Up from the first agent goes there, Up from
  // there to the prompt, so the same presses that leave stock's list leave this one
  // and an extra press cannot reach the prompt history. Keys here never touch the
  // history; only typed text moves to the prompt.
  // With workflow rows alone there is no main position, as in Claude Code.
  topRow(order = this.agentOrder()) { return order.some(id => this.agents.has(id)) || this.viewing !== 'main' ? -1 : 0; }
  onAgentKey(k) {
    const order = this.agentOrder();
    if (this.workflows?.rowKey(order[this.agentSel], k)) {
      this.rowOrder = this.agentOrder(); this.agentSel = Math.min(this.agentSel, this.rowOrder.length - 1); if (!this.rowOrder.length) this.focus = 'input';
      return this.render();
    }
    if (k.name === 'up') { if (this.agentSel <= this.topRow()) this.focus = 'input'; else this.agentSel--; }
    else if (k.name === 'down') this.agentSel = Math.min(order.length - 1, this.agentSel + 1);
    else if (k.name === 'escape') this.focus = 'input';
    else if (k.name === 'return') {
      const id = order[this.agentSel];
      this.view(!id || this.viewing === id ? 'main' : id); this.focus = 'input';
    } else if (k.seq === 'x') {
      const id = order[this.agentSel];
      const a = this.agents.get(id);
      if (a?.status === 'running') this.stopAgent(a);
      else if (a) {
        a.cleared = true; if (this.viewing === id) this.view('main');
        this.rowOrder = this.agentOrder(); this.agentSel = Math.min(this.agentSel, this.rowOrder.length - 1); if (!this.rowOrder.length) this.focus = 'input';
      }
    } else if (k.seq && !k.ctrl && k.seq.length === 1 && k.seq >= ' ') { this.focus = 'input'; this.editor.key(k); }
    this.render();
  }
  // Tab switch: a key ({ last: true } or { goto: n }, see tabkeys.js) or the band's
  // @plaude_req ({ click: n } for a click on a thread there, src/plaude.js).
  onTabKey(tab) {
    if (!this.tabs.request(tab)) return;
    this.view('main');
    if (this.focus === 'agents') this.focus = 'input';
    this.render();
  }
  wheelScrolls() { return !(this.search || ((this.prompt?.onKey || this.prompt?.picker) && !this.transcriptMode)); }
  // SGR mouse report (keys.js): the wheel scrolls wherever the pointer is
  // (src/wheel.js: how far); src/agentrows.js has the agent rows and the input; a left
  // click on the rows drawn while scrolled up goes to that prompt or to the bottom. The
  // wheel does nothing, as in Claude Code, on ctrl+r and over the /model, /config and
  // /resume lists.
  onMouse(m) {
    if (select.mouse(this, m)) return;
    if (this.prompt?.onMouse && !this.prompt.held && !this.transcriptMode && !this.search) { this.prompt.onMouse(m); return this.render(); }
    if (m.b & 64) {
      if (m.b & 2) return; // sideways wheel (66, 67)
      if (!this.wheelScrolls()) return;
      const up = !(m.b & 1);
      this.scrollBy(this.wheel.rows(up ? 1 : -1) * (up ? 1 : -1));
      return this.render();
    }
    const p = !this.transcriptMode && !this.search && this.prompt?.ask && this.askTop !== null ? this.prompt : null;
    const hit = p && !p.held ? p.hits.find(h => m.y === this.askTop + h.row + 1 && m.x >= h.x0 && m.x <= h.x1)?.id ?? null : null;
    if (p && m.b & 32) { if (p.hover !== hit) { p.hover = hit; this.render(); } return; }
    if (rowMouse(this, m)) return;
    if (m.b !== 0) return;
    const spot = this.clicks?.find(c => m.y === c.y && m.x >= c.x0 && m.x <= c.x1);
    if (!m.up) { this.pressed = spot?.y; this.pressedHit = spot ? null : hit; } // these act on release
    else if (spot && this.pressed === spot.y) { this.pressed = null; spot.go(); this.render(); }
    else if (hit && this.pressedHit === hit) { this.pressedHit = null; p.act(askClick(p, hit)); }
  }
  exit() {
    this.exiting = true;
    try { this.engine?.close(); } catch {}
    this.opts.onExit?.();
  }
}

function ago(ts) {
  const s = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (s < 60) return `${s}s ago`; const m = Math.floor(s / 60); if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60); if (h < 24) return `${h}h ago`; const d = Math.floor(h / 24); if (d < 30) return `${d}d ago`;
  if (d < 365) return `${Math.floor(d / 30)}mo ago`; return `${Math.floor(d / 365)}y ago`;
}
// What Claude reads when the user declines, as Claude Code words it.
const REJECTED = 'The user doesn\'t want to proceed with this tool use. The tool use was rejected (eg. if it was a file edit, the new_string was NOT written to the file). STOP what you are doing and wait for the user to tell you how to proceed.';
const newMessages = n => `${n} new message${n === 1 ? '' : 's'}`;
function toolTitle(b, whole) {
  const i = b.input || {};
  const arg = i.file_path || i.command || i.pattern || i.description || i.url || i.query || i.skill || '';
  return `${bold(b.name)}(${whole ? arg : oneLine(arg)})`;
}

export function prettyModel(id = '') {
  const m = /claude-(opus|sonnet|haiku|fable)-(\d+)(?:-(\d+))?/.exec(id);
  if (!m) return id;
  return `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}${m[3] && m[3].length <= 2 ? '.' + m[3] : ''}`;
}
