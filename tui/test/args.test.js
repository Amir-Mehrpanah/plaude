import test from 'node:test';
import assert from 'node:assert/strict';
import { parseArgs, helpArity, engineSpawner } from '../src/args.js';

const HELP = `Options:
  --add-dir <directories...>            More directories
  -d, --debug [filter]                  Enable debug mode
  --frobnicate <level>                  An invented flag that takes a value
  --zap                                 An invented boolean flag
  -n, --name <name>                     Set a display name
`;

test('args: help arity', () => {
  const a = helpArity(HELP);
  assert.equal(a['--add-dir'], '...'); assert.equal(a['-d'], '?'); assert.equal(a['--debug'], '?');
  assert.equal(a['--frobnicate'], 1); assert.equal(a['--zap'], 0); assert.equal(a['-n'], 1);
});

test('args: plaude argv keeps name and seed, consumes its own flags', () => {
  const r = parseArgs(['--permission-mode', 'auto', '--chrome', '--model', 'opus', '-n', 'my-plan', 'read the plan'], () => { throw new Error('help not needed'); });
  assert.deepEqual(r.opts, { permissionMode: 'auto', model: 'opus' });
  assert.deepEqual(r.pass, ['--chrome', '-n', 'my-plan']);
  assert.deepEqual(r.prompt, ['read the plan']);
});

test('args: an invented flag passes through with its value, unknown ones alone', () => {
  let asked = 0;
  const r = parseArgs(['--frobnicate', '7', '--zap', '--wholly-unknown', 'seed', '--x=1', '--add-dir', 'a', 'b', '-r', 'abc'], () => { asked++; return HELP; });
  assert.equal(asked, 1);
  assert.deepEqual(r.pass, ['--frobnicate', '7', '--zap', '--wholly-unknown', '--x=1', '--add-dir', 'a', 'b']);
  assert.deepEqual(r.prompt, ['seed']);
  assert.equal(r.opts.resume, 'abc');
});

test('args: -- ends the flags', () => {
  const r = parseArgs(['--zap', '--', '--not-a-flag'], HELP);
  assert.deepEqual(r.pass, ['--zap']); assert.deepEqual(r.prompt, ['--not-a-flag']);
});

test('args: the engine command line ends with the passed arguments', async () => {
  const spawnFn = engineSpawner(['--frobnicate', '7'], null);
  const child = spawnFn({ command: process.execPath, args: ['-e', 'console.log(JSON.stringify(process.argv.slice(1)))', '--', '--output-format', 'stream-json'], cwd: process.cwd(), env: process.env });
  let out = ''; child.stdout.on('data', d => { out += d; }); child.stdin.end();
  await new Promise(r => child.on('close', r));
  assert.deepEqual(JSON.parse(out), ['--output-format', 'stream-json', '--frobnicate', '7']);
});
