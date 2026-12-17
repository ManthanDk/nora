"""Times Ember's pipeline on 10 harmless tasks (no voice, no window). Run: python bench.py
Prints, per task: seconds until the first action starts, and seconds until it finishes."""
import sys
import time

import ember_web as w

TASKS = ["open calculator", "open paint", "open clock", "search dr doom", "search best pizza recipe",
         "open calculator then open clock", "open chrome and search the weather in london", "scroll down",
         "open settings", "scroll up"]


def main():
    c = w.Core()
    time.sleep(45)  # the app loads its voice and listening models at startup; measure after that, like real use
    c.speak_on = False
    c.live = True
    for _ in range(300):
        if w.core.port_open():
            break
        time.sleep(0.2)
    stamps = {}
    real = c.run_client

    def timed(task, instant=False):
        stamps.setdefault("first", time.time())
        t = time.time()
        ok = real(task, instant)
        stamps.setdefault("calls", []).append((task[:40], round(time.time() - t, 2)))
        return ok

    c.run_client = timed
    total = []
    for raw in (sys.argv[1:] or TASKS):
        stamps.clear()
        t0 = time.time()
        c.stop_flag.clear()
        c.pipeline(raw)
        t1 = time.time()
        first = stamps.get("first", t1) - t0
        total.append(t1 - t0)
        print(f"{raw[:44]:46} first action {first:5.2f}s   done {t1 - t0:5.2f}s   calls {stamps.get('calls')}", flush=True)
        time.sleep(0.8)
    print(f"average {sum(total) / len(total):.2f}s over {len(total)} tasks")
    w.os._exit(0)


main()
