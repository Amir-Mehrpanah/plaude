"""Run every tests/test*.py in its own process, several at once; tests/run.sh calls this.

Each module gets a fresh interpreter, so tests/hermetic.py gives it its own HOME, TMPDIR and
tmux socket dir. A module's child writes its result to a file as its last act: a child that
dies, or exits early even with status 0, leaves none and counts as a failure. So does a module
that holds no test. Modules in ALONE run one at a time after the others.
"""

import concurrent.futures
import glob
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))

ALONE = ()


def child(module, result_path):
    """Run one module as `unittest discover` would and write what happened to result_path."""
    suite = unittest.TestLoader().discover(HERE, pattern=module + ".py")
    loaded = suite.countTestCases()
    result = unittest.TextTestRunner(verbosity=0, warnings="default").run(suite)
    bad = [str(test) for test, _ in result.failures + result.errors]
    bad += ["{} (unexpected success)".format(test) for test in result.unexpectedSuccesses]
    with open(result_path, "w", encoding="utf-8") as handle:
        json.dump({"loaded": loaded, "ran": result.testsRun, "skipped": len(result.skipped),
                   "bad": bad}, handle)


def run(module, tmp):
    """Run `module` in a child; its result with `bad`, `took` and `output` always set."""
    result_path = os.path.join(tmp, module + ".json")
    log_path = os.path.join(tmp, module + ".log")
    env = dict(os.environ)
    env.pop("PLAUDE_TEST_HERMETIC", None)  # inherited, it would make the modules share one HOME
    began = time.monotonic()
    # A file, not a pipe: a process a test leaves behind would hold a pipe open.
    with open(log_path, "w", encoding="utf-8") as log:
        status = subprocess.call([sys.executable, os.path.abspath(__file__), module, result_path],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env)
    try:
        with open(result_path, encoding="utf-8") as handle:
            result = json.load(handle)
    except (OSError, ValueError):
        result = {"loaded": 0, "ran": 0, "skipped": 0, "bad": ["no result"]}
    else:
        if not result["loaded"]:
            result["bad"].append("no tests")
    if status and not result["bad"]:
        result["bad"].append("exit status {}".format(status))
    result["took"] = time.monotonic() - began
    with open(log_path, encoding="utf-8", errors="replace") as handle:
        result["output"] = handle.read()
    return result


def main():
    began = time.monotonic()
    paths = glob.glob(os.path.join(HERE, "test*.py"))
    paths.sort(key=os.path.getsize, reverse=True)  # the big ones first, so none starts last
    modules = [os.path.splitext(os.path.basename(path))[0] for path in paths]
    results = {}

    def done(module, result):
        results[module] = result
        print("{:4} {:5.1f}s {:4} tests  {}".format(
            "FAIL" if result["bad"] else "ok", result["took"], result["ran"], module), flush=True)
        if result["bad"]:
            print(result["output"], flush=True)

    with tempfile.TemporaryDirectory(prefix="plaude-suite-") as tmp:
        with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 1) as pool:
            running = {pool.submit(run, module, tmp): module
                       for module in modules if module not in ALONE}
            for future in concurrent.futures.as_completed(running):
                done(running[future], future.result())
        for module in modules:
            if module in ALONE:
                done(module, run(module, tmp))

    failed = sorted(module for module in results if results[module]["bad"])
    print("\nRan {} tests in {} modules in {:.1f}s ({} skipped)".format(
        sum(result["ran"] for result in results.values()), len(results),
        time.monotonic() - began, sum(result["skipped"] for result in results.values())))
    for module in failed:
        for name in results[module]["bad"]:
            print("FAILED {}: {}".format(module, name))
    print("FAILED" if failed or not results else "OK")
    return 1 if failed or not results else 0


if __name__ == "__main__":
    if len(sys.argv) == 3:
        child(sys.argv[1], sys.argv[2])
    else:
        sys.exit(main())
