/** Where the files come from: a public GitHub repository, or a folder on this computer. */

const API = "https://api.github.com/repos";
const RAW = "https://raw.githubusercontent.com";
const AT_ONCE = 32; // downloads side by side
const PAUSES = [1000, 4000, 12000]; // before a file is asked for again, in milliseconds
const TOOL = "uvx --from git+https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public subnet-auditor";

/** What the reader can do something about: the message is shown as it is, with a command to copy if there is one. */
export class Problem extends Error {
  constructor(message, command = "") {
    super(message);
    this.command = command;
  }
}

/** The command that does on the reader's computer what the page does; `where` is a folder or an address. */
export const command = (where, options = "") => `${TOOL} migrate apply ${where} --adapter${options}`;

/** What was typed, as {owner, name, ref}: owner/name, or any address that GitHub shows for a repository. */
export function address(text) {
  const site = /^(?:https?:\/\/|ssh:\/\/git@|git@)?(?:www\.)?github\.com[/:]/i;
  const typed = text.trim().replace(/[?#].*$/, "");
  const [owner = "", last = "", kind = "", ...rest] = typed.replace(site, "").replace(/\/+$/, "").split("/");
  const name = last.replace(/\.git$/, "");
  const fits = (part) => /^[\w.-]+$/.test(part) && !/^\.+$/.test(part);
  if (!fits(owner) || !fits(name) || (kind && !site.test(typed)))
    throw new Problem("Write the repository as owner/name, or paste its address from GitHub.");
  let ref = "";
  if (kind === "pull" && rest[0]) ref = `refs/pull/${rest[0]}/head`;
  else if (["tree", "blob", "commit"].includes(kind) && rest.length)
    ref = kind !== "tree" || /^[0-9a-f]{40}$/.test(rest[0]) ? rest[0] : rest.join("/");
  return { owner, name, ref };
}

/** The subnet's number that was typed, or undefined where none was. */
export function subnet(text) {
  const typed = text.trim().replace(/^(?:sn|subnet)?\s*#?\s*/i, "");
  if (!text.trim()) return undefined;
  if (!/^\d{1,5}$/.test(typed) || Number(typed) > 65535) throw new Problem("Write the subnet's number, such as 13.");
  return Number(typed);
}

/** Whether the tool reads this file; `rules` are the tool's own lists, written beside this page by build.py. */
export function isRead(path, rules) {
  const folders = path.split("/");
  const name = folders.pop();
  if (folders.some((one) => rules.folders.includes(one) || one.endsWith(".egg-info"))) return false;
  if (rules.locks.includes(name.toLowerCase())) return true;
  const dot = name.lastIndexOf(".");
  return !rules.names.includes(name) && !(dot > 0 && rules.endings.includes(name.slice(dot).toLowerCase()));
}

/** Split `files` ({path, size}) into what is read and what is too large for that; or say that it is too much. */
function choose(files, rules, what, where) {
  const read = files.filter((file) => isRead(file.path, rules));
  const small = read.filter((file) => file.size <= rules.file);
  const bytes = small.reduce((sum, file) => sum + file.size, 0);
  if (small.length > rules.count || bytes > rules.all)
    throw new Problem(
      `${what} has ${small.length.toLocaleString("en")} files (${(bytes / 1e6).toFixed(1)} MB) to read, too many for ` +
        "a browser tab. Run the tool on your computer instead:",
      command(where),
    );
  return { small: new Set(small), large: read.filter((file) => file.size > rules.file).map((file) => file.path) };
}

/**
 * The files of a public repository at one commit. Those that the tool does not read come without their
 * content, because a link may lead to them. Two questions to GitHub's API, one download for each file. For the
 * subnets that the page offers, build.py wrote the answers beside it: they work when the questions are used up.
 */
export async function github({ owner, name, ref }, rules, options = {}) {
  const { say = () => {}, signal, fetch = globalThis.fetch, pause = wait } = options;
  const ask = async (path) => {
    const answer = await get(`${API}/${path}`, { fetch, signal });
    if (answer.ok) return answer.json();
    if (answer.headers.get("x-ratelimit-remaining") === "0") {
      const again = new Date(1000 * answer.headers.get("x-ratelimit-reset"));
      throw new Problem(
        "GitHub answers 60 questions an hour from one address without an account, and they are used up. It goes on at " +
          `${again.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}. Until then, open the folder or a zip.`,
      );
    }
    if (answer.status === 404 || answer.status === 422)
      throw new Problem(
        ref
          ? `GitHub has no public repository ${owner}/${name} with ${ref}. Check both names.`
          : `GitHub has no public repository ${owner}/${name}. Check the name; if it is private, open its folder.`,
      );
    if (answer.status === 409) throw new Problem(`${owner}/${name} is empty.`);
    throw new Problem(`GitHub answered with an error (${answer.status}). Try again in a minute.`);
  };

  const listed = async () => {
    const [commit] = await ask(`${owner}/${name}/commits?per_page=1${ref && `&sha=${encodeURIComponent(ref)}`}`);
    if (!commit) throw new Problem(`${owner}/${name} is empty.`);
    const home = commit.html_url.split("/").slice(3, 5).join("/"); // its name of today, if it was renamed
    const answer = await ask(`${home}/git/trees/${commit.commit.tree.sha}?recursive=1`);
    return { ...answer, name: home, sha: commit.sha, time: Date.parse(commit.commit.committer.date) };
  };
  const kept = async () => {
    const answer = await get(`known/${ref}.json`, { fetch, signal });
    return answer.ok ? answer.json() : listed();
  };

  say({ step: "commit" });
  const isKept = rules.known?.[ref]?.toLowerCase() === `${owner}/${name}`.toLowerCase();
  const { name: home, sha, time, tree, truncated } = await (isKept ? kept() : listed());
  const where = `https://github.com/${home}`;
  if (truncated)
    throw new Problem(`${home} is too large for a browser tab. Run the tool on your computer instead:`, command(where));
  const isLink = (one) => one.mode === "120000";
  const { small, large } = choose(tree.filter((one) => one.type === "blob" && !isLink(one)), rules, home, where);

  const files = [];
  const wanted = [];
  for (const one of tree) {
    if (one.type === "tree") continue;
    const file = one.type === "commit" ? { path: one.path, folder: true } : { path: one.path };
    files.push(file);
    if (isLink(one) || small.has(one)) wanted.push([file, isLink(one)]);
  }
  let done = 0;
  const next = wanted.values();
  const some = async () => {
    for (const [file, link] of next) {
      const path = file.path.split("/").map(encodeURIComponent).join("/");
      const bytes = await download(`${RAW}/${home}/${sha}/${path}`, file.path, { fetch, signal, pause });
      if (link) file.link = new TextDecoder().decode(bytes);
      else file.bytes = bytes;
      say({ step: "files", done: ++done, of: wanted.length });
    }
  };
  await Promise.all(Array.from({ length: AT_ONCE }, some)).catch((error) => {
    wanted.length = 0; // the other downloads stop, too
    throw error;
  });
  return {
    files,
    large,
    name: home,
    sha,
    time,
    lines: `${where}/blob/${sha}/`,
    address: where,
  };
}

/** The same of a folder that the reader opened: `list` is what an <input webkitdirectory> holds. */
export async function folder(list, rules, { say = () => {} } = {}) {
  const inside = (file) => file.webkitRelativePath.split("/").slice(1).join("/");
  const all = [...list]
    .map((file) => ({ file, path: inside(file), size: file.size }))
    .filter(({ path }) => !path.split("/").slice(0, -1).some((one) => rules.folders.includes(one)));
  if (!all.length) throw new Problem("That folder has no files. Open the folder that holds the repository.");
  const name = all[0].file.webkitRelativePath.split("/")[0];
  const { small, large } = choose(all, rules, name, ".");
  const files = [];
  let done = 0;
  for (const one of all) {
    if (!small.has(one)) files.push({ path: one.path });
    else {
      files.push({ path: one.path, bytes: new Uint8Array(await one.file.arrayBuffer()) });
      say({ step: "files", done: ++done, of: small.size });
    }
  }
  const time = Math.max(...[...small].map((one) => one.file.lastModified), 0);
  return { files, large, name, sha: "", time, lines: "" };
}

async function download(url, path, { fetch, signal, pause }) {
  const once = async () => {
    const answer = await fetch(url, { signal });
    return answer.ok ? new Uint8Array(await answer.arrayBuffer()) : answer.status;
  };
  for (let turn = 0; ; turn++) {
    const got = await once().catch((error) => {
      if (signal?.aborted) throw error;
      return "no connection";
    });
    if (got instanceof Uint8Array) return got;
    if (turn === PAUSES.length || (got < 500 && got !== 429))
      throw new Problem(`GitHub did not hand over ${path} (${got}). Try again in a minute.`);
    await pause(PAUSES[turn], signal);
  }
}

async function get(url, { fetch, signal }) {
  try {
    return await fetch(url, { signal, headers: { Accept: "application/vnd.github+json" } });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new Problem("GitHub could not be reached. Check your connection, then try again.");
  }
}

const wait = (ms, signal) =>
  new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => (clearTimeout(timer), reject(signal.reason)), { once: true });
  });
