# Config: numbers and paths live in config files

A default: the project's own instructions or the brief win where they differ.

- Put every meaningful number and path in a config file, not in the code: sizes, rates,
  thresholds, tolerances, timings, file locations. Use the project's existing config file if it
  has one.
- Give each entry a clear name, and its unit where it has one.
- A true constant (a mathematical or physical constant, a value fixed by a format or protocol)
  stays in the code and gets a name.
