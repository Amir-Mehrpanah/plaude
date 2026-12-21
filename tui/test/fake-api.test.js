// The fake API's scripted replies (parity/replies.js), over HTTP on a free port.
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';

test('x:<name> scripts a turn; other prompts are answered as before', async (t) => {
  const fake = spawn(process.execPath, [fileURLToPath(new URL('./fake-anthropic.js', import.meta.url)), '0'],
    { env: { ...process.env, FAKE_READY: '1', FAKE_PROJ: '/p' }, stdio: ['ignore', 'pipe', 'inherit'] });
  t.after(() => fake.kill());
  const [line] = await once(fake.stdout, 'data');
  const port = /listening on (\d+)/.exec(line)[1];
  const post = messages => fetch(`http://127.0.0.1:${port}/v1/messages`,
    { method: 'POST', body: JSON.stringify({ model: 'm', tools: [{ name: 'Edit' }], messages }) });
  const ask = async (...messages) => (await (await post(messages)).json()).content[0];
  const user = content => ({ role: 'user', content });
  const result = user([{ type: 'tool_result', tool_use_id: 'x', content: 'ok' }]);

  const read = await ask(user('x:edit'));
  assert.deepEqual([read.name, read.input.file_path], ['Read', '/p/a.py']);
  assert.equal((await ask(user('x:edit'), result)).name, 'Edit');
  assert.equal((await ask(user('x:edit'), result, result)).text, 'Done.');
  assert.equal((await post([user('x:err')])).status, 400);
  assert.equal((await ask(user('write file please'))).name, 'Write');
  assert.equal((await ask(user('write file please'), result)).text, 'Done.');
  assert.equal((await ask(user('x:constructor'))).text, 'Hello from the fake model.');
});
