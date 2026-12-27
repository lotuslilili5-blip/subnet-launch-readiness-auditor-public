"""Every request of one run of the tool, as it happens."""
import io, json, os, sys, threading, time, urllib.error
sys.path.insert(0, os.environ["ROOT"])
import auditor.chain as chain
real, began, lock, shown = chain.urllib.request.urlopen, time.monotonic(), threading.Lock(), set()
def say(*words):
    with lock: print(f"{time.monotonic() - began:6.1f}", *words, file=sys.__stderr__, flush=True)
def opened(request, *a, **k):
    if "opentensor" not in getattr(request, "full_url", ""): return real(request, *a, **k)
    body = json.loads(request.data); body = body if isinstance(body, list) else [body]; start = time.monotonic()
    names = ",".join(sorted({one["method"].split("_")[1] for one in body}))
    try: reply = real(request, *a, **k)
    except urllib.error.HTTPError as error:
        text = error.read(400).decode(errors="replace"); say(len(body), names, "HTTP", error.code, dict(error.headers) if error.code not in shown else "", text if error.code not in shown else ""); shown.add(error.code); raise
    except Exception as error: say(len(body), names, type(error).__name__, error); raise
    text = reply.read(); told = json.loads(text); told = told if isinstance(told, list) else [told]
    wrong = [one["error"] for one in told if "error" in one]
    say(len(body), names, f"{time.monotonic() - start:.1f} s", len(text), "bytes", f"{len(wrong)} refused" if wrong else "")
    for one in wrong[:1]:
        if len(shown) < 6: shown.add(str(time.time())); say("   ", json.dumps(one)[:700])
    return io.BytesIO(text)
chain.urllib.request.urlopen = opened
from auditor.__main__ import main
code = main(sys.argv[1:]); say("exit", code)
