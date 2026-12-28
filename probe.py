"""How does the archive node answer this machine? Counts, times and refusals, while the scores of all subnets are read."""
import collections, sys, threading, time
sys.path[:0] = [".", "tools"]
from auditor import chain
real, C, T0, log = chain._Line._answers, collections.Counter(), time.time(), []
def seen(self, sent):
    t = time.time()
    try:
        a = real(self, sent); C["ok"] += 1; return a
    except BaseException as e:
        C[type(e).__name__ + str(getattr(e, "code", ""))] += 1
        log.append((round(t - T0), len(sent), type(e).__name__, getattr(e, "code", ""), str(dict(e.headers).get("Retry-After")) if getattr(e, "headers", None) else "", str(e)[:80])); raise
    finally:
        C["questions"] += len(sent); C["ms"] += round(1000 * (time.time() - t)); C["lane"] = max(C["lane"], round(time.time() - t))
chain._Line._answers = seen
import check_scores
def tell():
    while True:
        time.sleep(15); print(round(time.time() - T0), dict(C), log[-3:], flush=True)
threading.Thread(target=tell, daemon=True).start()
try: check_scores.main([])
finally: print(dict(C), round(time.time() - T0), "s", len(log)); [print(one) for one in log[:60]]
