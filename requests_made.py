import sys, time, os, io, contextlib, json, collections
sys.path.insert(0, os.environ.get("ROOT", "/home/user/subnet-launch-readiness-auditor"))
import auditor.chain as chain
real = chain.urllib.request.urlopen; began = time.monotonic(); when, sizes, bad = [], [], collections.Counter()
def opened(request, *a, **k):
    if "opentensor" in getattr(request, "full_url", ""):
        body = json.loads(request.data); when.append(time.monotonic() - began); sizes.append(len(body) if isinstance(body, list) else 1)
        try: reply = real(request, *a, **k)
        except Exception as error: bad[str(error)[:60]] += 1; raise
        text = reply.read(); took = time.monotonic() - began - when[-1]; n = text.count(b"rate limit exceeded")
        if os.environ.get('SHOW'): print(f"{when[-1]:6.1f} asked {sizes[-1] if False else (len(body) if isinstance(body, list) else 1)} refused {n} took {took:.1f}", flush=True)
        if n:
            bad["work limit"] += n
            if bad["work limit"] == n: print(f"{when[-1]:.1f}", text[text.find(b'"error"'):][:400].decode(), flush=True)
        return io.BytesIO(text)
    return real(request, *a, **k)
chain.urllib.request.urlopen = opened
from auditor.__main__ import main
import auditor.update.memory as memory
memory.COPY = os.environ.get('COPY', memory.COPY)
import faulthandler, threading
TRACE = os.environ.get('TRACE')
if TRACE: faulthandler.dump_traceback_later(float(TRACE), exit=True)
out, err = io.StringIO(), io.StringIO()
try:
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err): code = main(sys.argv[1:])
except SystemExit as e: code = e.code
most = max((sum(t <= x < t + 60 for x in when) for t in when), default=0)
print(sys.argv[1:], "exit", code, f"{time.monotonic()-began:.0f} s;", sum(sizes), "questions in", len(sizes), "requests; most in 60 s:", most, dict(bad), collections.Counter(sizes).most_common(5), err.getvalue()[-200:], flush=True)

print('   ', [line for line in out.getvalue().splitlines() if 'picked at random' in line], len(out.getvalue()))
