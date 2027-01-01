/** Python in this tab: Pyodide with the tool as it is. It reads the files that the page hands over and runs none. */
import { loadPyodide } from "./pyodide/pyodide.mjs";

const python = start();
python.catch(() => {}); // it is said when a check needs Python

async function start() {
  const tool = fetch("tool.zip").then((answer) => answer.arrayBuffer());
  const py = await loadPyodide();
  py.unpackArchive(await tool, "zip", { extractDir: "/tool" });
  py.runPython('import sys; sys.path.insert(0, "/tool")');
  return { py, job: py.pyimport("job") };
}

let answers = 0; // of the chain, to the question that is worked on

/** Ask the chain: Python waits for the answer, and in a worker nothing else has to. */
function send(address, body) {
  const request = new XMLHttpRequest();
  request.open("POST", address, false);
  request.timeout = 20_000;
  request.setRequestHeader("Content-Type", "application/json");
  request.send(body);
  if (request.status === 429) throw new Error("the node wants a rest");
  postMessage({ step: "chain", count: ++answers });
  return request.responseText;
}

/** What the chain says about the subnet `netuid` of a `network`, why the `pay` of a miner changed, what an `error` is about, or one check, against `chain` if it is there. The page hears `step` before each step, then `answer`, `refused` (with the reason) or `failed`. */
onmessage = async ({ data: { netuid, network, pay, error: asked, name, files, time, zip, chain, address } }) => {
  postMessage({ step: "python" });
  try {
    const { py, job } = await python;
    if (asked !== undefined) return postMessage({ answer: job.explain(asked) });
    answers = 0;
    if (pay !== undefined) return postMessage({ answer: job.pay(pay, send) });
    if (netuid !== undefined) {
      postMessage({ step: "chain" });
      return postMessage({ answer: job.subnet(netuid, send, network) });
    }
    py.runPython('import shutil; shutil.rmtree("/work", ignore_errors=True)');
    let folder = `/work/${name.split("/").at(-1)}`; // the tool knows a repository by the name of its folder
    py.FS.mkdirTree(folder);
    if (zip) folder = String(job.unzip(py.toPy(zip), folder));
    else for (const file of files) write(py.FS, `${folder}/${file.path}`, file, time);
    postMessage({ answer: job.answer(folder, (step) => postMessage({ step }), chain, address) });
  } catch (error) {
    const why = String(error.message || error).trimEnd().split("\n").at(-1); // the last line of a traceback
    postMessage(why.startsWith("job.Refused: ") ? { refused: why.slice(13) } : { failed: why });
  }
};

function write(FS, path, { bytes, link, folder }, time) {
  if (folder) return FS.mkdirTree(path);
  FS.mkdirTree(path.slice(0, path.lastIndexOf("/")));
  if (link !== undefined) return FS.symlink(link, path);
  FS.writeFile(path, bytes ?? "");
  FS.utime(path, time, time);
}
