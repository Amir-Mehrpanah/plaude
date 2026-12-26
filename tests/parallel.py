"""Run every tests/test*.py in its own process, several at once; tests/run.sh calls this.

Each module gets a fresh interpreter, so tests/hermetic.py gives it its own HOME, TMPDIR and
tmux socket dir. A module's child writes its result to a file as its last act: a child that
dies, or exits early even with status 0, leaves none and counts as a failure. So does a module
that holds no test. Modules in ALONE run one at a time after the others; a module in SPLIT is
dealt out test by test to that many children.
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

# These assert that a call took under a second or two, which a loaded machine can break.
ALONE = ("test_kwmatch", "test_plans_fence_hook")
# Over two minutes in one process, nearly all of it waiting.
SPLIT = {"test_threads": 6}


def tests_in(suite):
    """Every test case in `suite`, in the order it would run."""
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from tests_in(item)
        else:
            yield item


def child(module, part, parts, result_path):
    """Run every `parts`-th test of a module, from the `part`-th on; write what happened to
    result_path."""
    suite = unittest.TestLoader().discover(HERE, pattern=module + ".py")
    suite = unittest.TestSuite(list(tests_in(suite))[part::parts])
    loaded = suite.countTestCases()
    result = unittest.TextTestRunner(verbosity=0, warnings="default").run(suite)
    bad = [str(test) for test, _ in result.failures + result.errors]
    bad += ["{} (unexpected success)".format(test) for test in result.unexpectedSuccesses]
    with open(result_path, "w", encoding="utf-8") as handle:
        json.dump({"loaded": loaded, "ran": result.testsRun, "skipped": len(result.skipped),
                   "bad": bad}, handle)


def run(module, part, parts, tmp):
    """Run part of `module` in a child; its result with `bad`, `took` and `output` always set."""
    result_path = os.path.join(tmp, "{}.{}.json".format(module, part))
    log_path = os.path.join(tmp, "{}.{}.log".format(module, part))
    env = dict(os.environ)
    env.pop("PLAUDE_TEST_HERMETIC", None)  # inherited, it would make the modules share one HOME
    began = time.monotonic()
    # A file, not a pipe: a process a test leaves behind would hold a pipe open.
    with open(log_path, "w", encoding="utf-8") as log:
        status = subprocess.call([sys.executable, os.path.abspath(__file__), module, str(part),
                                  str(parts), result_path],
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
    jobs = [(module if parts == 1 else "{} {}/{}".format(module, part + 1, parts),
             module, part, parts)
            for module in modules for parts in (SPLIT.get(module, 1),) for part in range(parts)]
    results = {}

    def done(name, result):
        results[name] = result
        print("{:4} {:5.1f}s {:4} tests  {}".format(
            "FAIL" if result["bad"] else "ok", result["took"], result["ran"], name), flush=True)
        if result["bad"]:
            print(result["output"], flush=True)

    with tempfile.TemporaryDirectory(prefix="plaude-suite-") as tmp:
        with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 1) as pool:
            running = {pool.submit(run, module, part, parts, tmp): name
                       for name, module, part, parts in jobs if module not in ALONE}
            for future in concurrent.futures.as_completed(running):
                done(running[future], future.result())
        for name, module, part, parts in jobs:
            if module in ALONE:
                done(name, run(module, part, parts, tmp))

    failed = sorted(name for name in results if results[name]["bad"])
    print("\nRan {} tests in {} modules in {:.1f}s ({} skipped)".format(
        sum(result["ran"] for result in results.values()), len(modules),
        time.monotonic() - began, sum(result["skipped"] for result in results.values())))
    for name in failed:
        for what in results[name]["bad"]:
            print("FAILED {}: {}".format(name, what))
    print("FAILED" if failed or not results else "OK")
    return 1 if failed or not results else 0


if __name__ == "__main__":
    if len(sys.argv) == 5:
        child(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
    else:
        sys.exit(main())
