"""How fast may the public archive node be asked from this machine? At most 260 small questions."""
import json, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
URL = "https://archive.chain.opentensor.ai"
start = time.monotonic()
def ask(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = urllib.request.Request(URL, body, {"Content-Type": "application/json", "User-Agent": "subnet-auditor"})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            told = json.loads(answer.read()); kind = "error:" + str(told["error"])[:90] if "error" in told else "ok"
            return kind, told.get("result"), {}
    except urllib.error.HTTPError as error:
        head = {k: v for k, v in error.headers.items() if k.lower() in ("retry-after", "server", "via", "x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset", "ratelimit", "ratelimit-policy")}
        return str(error.code), error.read(160).decode(errors="replace"), head
    except OSError as error:
        return type(error).__name__, None, {}
def say(*words): print(f"{time.monotonic() - start:6.1f}", *words, flush=True)
kind, head, extra = ask("chain_getFinalizedHead", []); say("head", kind, extra)
number = int(ask("chain_getHeader", [head])[1]["number"], 16); say("block", number)
key = "0x658faa385070e074c85bf6b568cf0555696e262a16e52255a69d8acd793541460000"
hashes = ask("chain_getBlockHash", [[number - 3600 * n for n in range(1, 200)]])[1]; say("hashes", len(hashes))
count = {}
def one(at): return ask("state_queryStorageAt", [[key], at])
def burst(name, workers, blocks, apart=0.0):
    told = []
    with ThreadPoolExecutor(workers) as pool:
        for n, (kind, body, extra) in enumerate(pool.map(one, blocks)):
            told.append(kind)
            if kind != "ok" and told.count(kind) == 1: say(name, "question", n, kind, body, extra)
            if apart: time.sleep(apart)
    say(name, {k: told.count(k) for k in set(told)}, "".join("." if k == "ok" else "x" for k in told))
burst("8 at once", 8, hashes[:80])
for n in range(20):
    kind, body, extra = one(hashes[80 + n])
    if kind == "ok": say("free again after", n, "tries"); break
    say("try", n, kind, extra); time.sleep(3)
burst("1 after the other, 0.5 s", 1, hashes[100:140], 0.5)
burst("2 at once", 2, hashes[140:199])
