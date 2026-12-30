/** The form: fetch a repository, let the tool read it in a worker, show what it found. */
import { Problem, address, command, folder, github, subnet } from "./source.js";
import { commands, el, many, show } from "./result.js";

const [form, field, netuid, network, status, step, progress, stop, problem, page] = [
  "ask", "repository", "netuid", "network", "status", "step", "progress", "stop", "problem", "result",
].map((id) => document.getElementById(id));
const rules = fetch("tool.json").then((answer) => answer.json());
rules.catch(() => {}); // it is said when a check needs them
let worker; // Python takes seconds to start, so it is kept for the next check
let running; // the check that runs now
let checked = false; // a delayed example must never replace a failed or cancelled check
let made = ""; // the address of the patch that was made last

const STEPS = {
  chain: () => "Asking the chain for the subnet's settings",
  commit: () => "Asking GitHub for the newest commit",
  files: ({ done, of }) => (of ? `Reading ${number(done)} of ${many(of, "file")}` : "Reading the files"),
  python: () => "Starting Python in this tab",
  migration: () => "Looking for what bittensor 11 breaks, and writing the patch",
  audit: () => "Running the launch check",
};
const number = (count) => count.toLocaleString("en");

function say(told) {
  step.textContent = STEPS[told.step](told);
  if (told.of) [progress.max, progress.value] = [told.of, told.done];
  else progress.removeAttribute("value");
}

const start = () => (worker ??= new Worker("worker.js", { type: "module" }));

function examine(task, signal) {
  const mine = start();
  const end = () => {
    mine.terminate();
    if (worker === mine) worker = undefined;
  };
  return new Promise((resolve, reject) => {
    signal.addEventListener("abort", () => (end(), reject(signal.reason)), { once: true });
    mine.onerror = (event) => (event.preventDefault?.(), end(), reject(new Error(event.message || "no worker")));
    mine.onmessage = ({ data }) => {
      if (data.step) say(data);
      else if (data.answer) resolve(JSON.parse(data.answer));
      else if (data.refused) reject(new Problem(data.refused));
      else end(), reject(new Error(data.failed));
    };
    mine.postMessage(task, (task.files ?? [task.zip ?? {}]).flatMap(({ bytes, buffer }) => bytes?.buffer ?? buffer ?? []));
  });
}

/** Run one check; `read` gets the files. A check that still runs is stopped. */
async function check(read, where) {
  running?.abort();
  const mine = (running = new AbortController());
  checked = true;
  page.replaceChildren();
  if (made) URL.revokeObjectURL(made);
  made = "";
  problem.hidden = true;
  status.hidden = false;
  start();
  try {
    say({ step: "files", done: 0, of: 0 });
    const asked = subnet(netuid.value);
    let chain;
    let unasked = "";
    if (asked !== undefined) {
      chain = await examine({ netuid: asked, network: network.value }, mine.signal).catch((error) => {
        if (!(error instanceof Problem) || where === "") throw error;
        unasked = error.message; // the rest of the check needs no chain
      });
      mine.signal.throwIfAborted();
    }
    const source = await read({ rules: await rules, say: (told) => running === mine && say(told), signal: mine.signal, chain });
    mine.signal.throwIfAborted();
    const { files, ...from } = source;
    const result = await examine({ name: from.name, time: from.time, files, zip: from.zip, chain: chain && JSON.stringify(chain), address: from.address }, mine.signal);
    mine.signal.throwIfAborted();
    const { patch, ...shown } = result;
    made = URL.createObjectURL(new Blob([patch], { type: "text/x-patch" }));
    show(page, { result: shown, source: { ...from, unasked }, patch: made, run: command(".", " --write") });
    document.getElementById("found").focus();
  } catch (error) {
    if (mine.signal.aborted) return;
    const known = error instanceof Problem;
    const text = known ? error.message : `The check stopped with an error (${error.message}). Run the tool on your computer instead:`;
    const run = known ? error.command : command(where);
    problem.replaceChildren(el("p", { textContent: text }), run ? commands(run) : "");
    problem.hidden = false;
  } finally {
    if (running === mine) {
      running = undefined;
      status.hidden = true;
    }
  }
}

function repository(text) {
  check(({ rules, say, signal, chain }) => {
    if (!text && !chain) throw new Problem("Write the subnet's number, such as 13, or its repository as owner/name.");
    if (!text && chain && !chain.named)
      throw new Problem(`The chain names no repository on GitHub for subnet ${chain.netuid}. Write it beside the number.`);
    return github(address(text || chain?.named || ""), rules, { say, signal });
  }, text);
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (netuid.value.includes("/") && !field.value.trim()) [field.value, netuid.value] = [netuid.value, ""]; // an address in the first field
  const text = field.value.trim();
  const typed = netuid.value.trim();
  const parts = Object.entries({ repo: text, netuid: typed, network: typed && network.value !== "finney" ? network.value : "" }).filter(([, value]) => value);
  const readable = (value) => encodeURIComponent(value).replaceAll("%2F", "/").replaceAll("%3A", ":");
  history.replaceState(null, "", `?${parts.map(([name, value]) => `${name}=${readable(value)}`).join("&")}`);
  repository(text);
});
/** What an error or a name is about. It has its own place on the page, and stops a check that still runs. */
const [question, error, answer] = ["lookup", "error", "answer"].map((id) => document.getElementById(id));
question.addEventListener("submit", async (event) => {
  event.preventDefault();
  running?.abort();
  const mine = (running = new AbortController());
  status.hidden = true;
  answer.replaceChildren(el("p", { textContent: "Looking it up" }));
  try {
    const [name, ...said] = await examine({ error: error.value }, mine.signal);
    const lines = said.map((line) => el("li", { textContent: line.replace(/^- /, "") }));
    answer.replaceChildren(el("p", {}, el("code", { textContent: name })), el("ul", {}, ...lines));
  } catch (failure) {
    if (mine.signal.aborted) return answer.replaceChildren();
    answer.replaceChildren(el("p", { textContent: `This stopped with an error (${failure.message}).` }));
  } finally {
    if (running === mine) running = undefined;
  }
});
question.addEventListener("focusin", start, { once: true });
form.addEventListener("focusin", start, { once: true });
form.addEventListener("pointerenter", start, { once: true });
stop.addEventListener("click", () => {
  running?.abort();
  running = undefined;
  status.hidden = true;
  field.focus();
});
document.getElementById("folder").addEventListener("change", ({ target }) => {
  const list = [...target.files];
  target.value = "";
  if (list.length) local(({ rules, say }) => folder(list, rules, { say }));
});
document.getElementById("zip").addEventListener("change", ({ target }) => {
  const [file] = target.files;
  target.value = "";
  if (!file) return;
  local(async () => ({
    name: file.name.replace(/\.zip$/i, ""), sha: "", time: 0, lines: "", large: [], zip: new Uint8Array(await file.arrayBuffer()),
  }));
});

function local(read) {
  field.value = "";
  history.replaceState(null, "", location.pathname);
  check(read, ".");
}

const replay = document.querySelector("#sn50 pre");
replay.replaceWith(commands(replay.textContent));

function revealCase() {
  if (location.hash === "#sn50") document.getElementById("sn50").open = true;
}
revealCase();
window.addEventListener("hashchange", revealCase);

const wanted = new URLSearchParams(location.search);
if (wanted.get("repo") || wanted.get("netuid")) {
  field.value = wanted.get("repo") ?? "";
  netuid.value = wanted.get("netuid") ?? "";
  if (wanted.get("network") === "test") network.value = "test";
  repository(field.value.trim());
} else {
  fetch("example.json").then((answer) => answer.json()).then((example) => {
    if (checked) return;
    show(page, { ...example, patch: "example.patch", run: command(".", " --write"), title: "An example: the official subnet template" });
  });
}
