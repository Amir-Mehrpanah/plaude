// ctrl+z: the terminal is given back and the process group stopped, as Claude Code does it;
// `fg` puts the screen, the mouse and the paste modes back.
export const SUSPENDED = 'Claude Code is suspended. Run `fg` to bring it back · ctrl+_ to undo typing';

// The whole group, so that a script that started the tui stops with it and its shell gets
// the terminal. Under no job control nothing stops, and the tui is simply drawn again.
export function suspend(app, stop = () => process.kill(0, 'SIGTSTP')) {
  if (process.platform === 'win32' || app.suspended) return;
  app.suspended = true;
  const { out, inp, fullscreen } = app;
  out.write('\x1b[?25h' + (app._mouse ? '\x1b[?1000l\x1b[?1006l\x1b[?1003l' : '') + (fullscreen ? '\x1b[?1049l' : '\n') + `\x1b[>4m\x1b[?2004l\n${SUSPENDED}\n`);
  app._mouse = false;
  inp.setRawMode?.(false);
  // From here on after `fg`: timers do not run while the process is stopped.
  const back = () => {
    if (!app.suspended) return;
    app.suspended = false; process.off('SIGCONT', back);
    inp.setRawMode?.(true);
    out.write((fullscreen ? '\x1b[?1049h\x1b[2J' : '') + '\x1b[?25l\x1b[?2004h\x1b[>4;2m');
    app._prev = null; app.liveHeight = 0; // every row is written again
    app.render();
  };
  process.on('SIGCONT', back);
  try { stop(); } catch {}
  setTimeout(back, 50);
}
