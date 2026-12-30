// node --test web/source.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { address, command, folder, github, isRead, Problem, subnet } from "./source.js";

import { patchSource } from "./result.js";

test("the download name stays a single shell argument", () => {
  assert.equal(patchSource({ name: "../name; echo $(x) ", sha: "123; command" }), "name-echo-x");
  assert.equal(patchSource({ name: "...", sha: "" }), "local");
  assert.equal(patchSource({ name: "a".repeat(300), sha: "" }).length, 80);
});

const RULES = {
  folders: ["node_modules", ".git", "dist"],
  endings: [".png", ".lock", ".gz"],
  names: ["poetry.lock"],
  locks: ["uv.lock", "poetry.lock"],
  file: 100,
  all: 400,
  count: 6,
};
const SHA = "539b77c30d60dea236ab1c48a3bde7f495caf516";
const API = "https://api.github.com/repos";
const RAW = `https://raw.githubusercontent.com/some/subnet/${SHA}`;
const NOW = async () => {}; // a pause that is over at once

const says = (pattern) => (error) => error instanceof Problem && pattern.test(error.message);
/** Refused, with the command that does the same on the reader's computer. */
const refuses = (pattern) => (error) => says(pattern)(error) && error.command === command("https://github.com/some/subnet");

/** GitHub as the page sees it: every address with its answer, and a list of what was asked. */
function hub(answers) {
  const asked = [];
  const fetch = async (url) => {
    asked.push(url);
    let answer = answers[url];
    if (typeof answer === "function") answer = answer();
    if (answer instanceof Error) throw answer;
    if (answer === undefined) return new Response('{"message":"Not Found"}', { status: 404 });
    if (answer instanceof Response) return answer.clone();
    return new Response(typeof answer === "string" ? answer : JSON.stringify(answer));
  };
  return { asked, fetch };
}

/** One answer after the other; the last one stays. */
const turns = (...answers) => () => (answers.length > 1 ? answers.shift() : answers[0]);

const commit = (home = "some/subnet") => [{
  sha: SHA,
  html_url: `https://github.com/${home}/commit/${SHA}`,
  commit: { tree: { sha: "7ree" }, committer: { date: "2026-07-07T10:00:00Z" } },
}];
const blob = (path, size = 3, mode = "100644") => ({ path, size, mode, type: "blob" });

test("an address can be written in every way that GitHub shows it", () => {
  const same = { owner: "some", name: "sub.net-1", ref: "" };
  for (const text of [
    "some/sub.net-1", " some/sub.net-1/ ", "github.com/some/sub.net-1", "https://github.com/some/sub.net-1",
    "http://www.github.com/some/sub.net-1/", "https://github.com/some/sub.net-1.git", "git@github.com:some/sub.net-1.git",
    "ssh://git@github.com/some/sub.net-1.git", "https://github.com/some/sub.net-1?tab=readme-ov-file#install",
    "https://github.com/some/sub.net-1/issues/12",
  ]) assert.deepEqual(address(text), same, text);
});

test("an address can name a branch, a commit or a pull request", () => {
  const ref = (rest) => address(`https://github.com/some/subnet/${rest}`).ref;
  assert.equal(ref("tree/main"), "main");
  assert.equal(ref("tree/feature/bittensor-11"), "feature/bittensor-11");
  assert.equal(ref(`commit/${SHA}`), SHA);
  assert.equal(ref(`tree/${SHA}/neurons`), SHA);
  assert.equal(ref(`blob/${SHA}/neurons/miner.py#L3`), SHA);
  assert.equal(ref("pull/987/files"), "refs/pull/987/head");
});

test("what is no address of GitHub is refused with the right form", () => {
  for (const text of ["", "subnet", "some/subnet/neurons", "https://gitlab.com/some/subnet", "some subnet", "a/..", "/x"])
    assert.throws(() => address(text), says(/owner\/name/), text);
});

test("a subnet's number can be written in every way, or left out", () => {
  for (const typed of ["13", " 13 ", "SN13", "sn 13", "#13", "subnet 13"]) assert.equal(subnet(typed), 13);
  assert.equal(subnet(" "), undefined);
  for (const typed of ["x", "13a", "-1", "1.5", "65536", "sn"]) assert.throws(() => subnet(typed), says(/subnet's number/));
});

test("the files that the tool reads", () => {
  for (const path of ["README.md", "neurons/miner.py", ".gitignore", ".github/workflows/ci.yml", "uv.lock", "a/poetry.lock"])
    assert.equal(isRead(path, RULES), true, path);
  for (const path of ["logo.PNG", "Cargo.lock", "node_modules/a.py", "a/dist/b.py", "x.egg-info/top.txt", "a.tar.gz"])
    assert.equal(isRead(path, RULES), false, path);
  assert.equal(isRead(".png", RULES), true, "a name that only starts with a dot has no ending");
});

test("a repository comes with its files, and with the names of those that are not read", async () => {
  const { asked, fetch } = hub({
    [`${API}/some/subnet/commits?per_page=1`]: commit(),
    [`${API}/some/subnet/git/trees/7ree?recursive=1`]: { truncated: false, tree: [
      { path: "neurons", type: "tree", mode: "040000" }, blob("neurons/miner.py"), blob("a b#?.py"), blob("logo.png", 9999),
      blob("CLAUDE.md", 9, "120000"), { path: "vendor/lib", type: "commit", mode: "160000" }, blob("data/big.json", 101),
    ] },
    [`${RAW}/neurons/miner.py`]: "one", [`${RAW}/a%20b%23%3F.py`]: "two", [`${RAW}/CLAUDE.md`]: "AGENTS.md",
  });
  const steps = [];
  const got = await github({ owner: "some", name: "subnet", ref: "" }, RULES, { fetch, pause: NOW, say: (step) => steps.push(step) });
  const text = (bytes) => new TextDecoder().decode(bytes);
  assert.deepEqual(got.files.map((file) => ({ ...file, ...(file.bytes && { bytes: text(file.bytes) }) })), [
    { path: "neurons/miner.py", bytes: "one" }, { path: "a b#?.py", bytes: "two" }, { path: "logo.png" },
    { path: "CLAUDE.md", link: "AGENTS.md" }, { path: "vendor/lib", folder: true }, { path: "data/big.json" },
  ]);
  assert.deepEqual(got.large, ["data/big.json"]);
  assert.equal(got.name, "some/subnet");
  assert.equal(got.sha, SHA);
  assert.equal(got.lines, `https://github.com/some/subnet/blob/${SHA}/`);
  assert.equal(got.time, Date.parse("2026-07-07T10:00:00Z"));
  assert.deepEqual(steps.at(-1), { step: "files", done: 3, of: 3 });
  assert.equal(asked.filter((url) => url.startsWith(API)).length, 2, "60 questions an hour are free: two for each check");
});

test("a subnet that the page offers needs no question to GitHub's API", async () => {
  const kept = { name: "some/subnet", sha: SHA, time: 1000, tree: [blob("neurons/miner.py"), blob("logo.png", 9999), blob("CLAUDE.md", 9, "120000")] };
  const { asked, fetch } = hub({ [`known/${SHA}.json`]: kept, [`${RAW}/neurons/miner.py`]: "one", [`${RAW}/CLAUDE.md`]: "AGENTS.md" });
  const rules = { ...RULES, known: { [SHA]: "some/subnet" } };
  const got = await github({ owner: "Some", name: "subnet", ref: SHA }, rules, { fetch, pause: NOW });
  assert.deepEqual(got.files.map((file) => file.path), ["neurons/miner.py", "logo.png", "CLAUDE.md"]);
  assert.deepEqual([got.name, got.sha, got.time, got.lines],
    ["some/subnet", SHA, 1000, `https://github.com/some/subnet/blob/${SHA}/`]);
  assert.equal(asked.filter((url) => url.startsWith(API)).length, 0);
  // the same commit under another name, and the subnet at another commit, are asked for as ever
  for (const at of [{ owner: "a", name: "fork", ref: SHA }, { owner: "some", name: "subnet", ref: "" }]) {
    const other = hub({});
    await assert.rejects(github(at, rules, { fetch: other.fetch, pause: NOW }), says(/no public repository/));
    assert.ok(other.asked[0].startsWith(API));
  }
});

test("a branch or a pull request is asked for by its name", async () => {
  const { asked, fetch } = hub({});
  await assert.rejects(github({ owner: "some", name: "subnet", ref: "refs/pull/9/head" }, RULES, { fetch, pause: NOW }),
    says(/refs\/pull\/9\/head/));
  assert.deepEqual(asked, [`${API}/some/subnet/commits?per_page=1&sha=refs%2Fpull%2F9%2Fhead`]);
});

test("a repository that was renamed is read under its new name", async () => {
  const { fetch } = hub({
    [`${API}/old/subnet/commits?per_page=1`]: commit("some/subnet"),
    [`${API}/some/subnet/git/trees/7ree?recursive=1`]: { truncated: false, tree: [blob("miner.py")] },
    [`${RAW}/miner.py`]: "one",
  });
  const got = await github({ owner: "old", name: "subnet", ref: "" }, RULES, { fetch, pause: NOW });
  assert.equal(got.name, "some/subnet");
});

test("what GitHub refuses is told with a way on", async () => {
  const at = { owner: "some", name: "subnet", ref: "" };
  const told = (answer) => github(at, RULES, { ...hub({ [`${API}/some/subnet/commits?per_page=1`]: answer }), pause: NOW });
  await assert.rejects(told(undefined), says(/no public repository.*open its folder/s));
  await assert.rejects(told([]), says(/empty/));
  await assert.rejects(told(new Response("{}", { status: 409 })), says(/empty/));
  await assert.rejects(told(new TypeError("Failed to fetch")), says(/could not be reached/));
  await assert.rejects(told(new Response("{}", { status: 500 })), says(/500/));
  const headers = { "x-ratelimit-remaining": "0", "x-ratelimit-reset": String(Date.UTC(2026, 11, 25, 12, 30) / 1000) };
  const time = new Date(Date.UTC(2026, 11, 25, 12, 30)).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  await assert.rejects(told(new Response("{}", { status: 403, headers })), says(new RegExp(`60 questions.*${time}.*folder`, "s")));
});

test("a repository that is too much for a tab is not downloaded", async () => {
  const told = (tree, truncated = false) => github({ owner: "some", name: "subnet", ref: "" }, RULES, {
    ...hub({
      [`${API}/some/subnet/commits?per_page=1`]: commit(),
      [`${API}/some/subnet/git/trees/7ree?recursive=1`]: { truncated, tree },
    }),
    pause: NOW,
  });
  await assert.rejects(told([], true), refuses(/too large/));
  await assert.rejects(told([1, 2, 3, 4, 5, 6, 7].map((n) => blob(`${n}.py`))), refuses(/7 files/));
  await assert.rejects(told([1, 2, 3, 4, 5].map((n) => blob(`${n}.py`, 90))), refuses(/0\.0 MB/));
});

test("a file that GitHub is slow with is asked for again, and in the end named", async () => {
  const slow = () => new Response("", { status: 429 });
  const answers = {
    [`${API}/some/subnet/commits?per_page=1`]: commit(),
    [`${API}/some/subnet/git/trees/7ree?recursive=1`]: { truncated: false, tree: [blob("miner.py")] },
    [`${RAW}/miner.py`]: turns(slow(), new TypeError("Failed to fetch"), "one"),
  };
  const pauses = [];
  const options = { pause: async (ms) => pauses.push(ms) };
  const got = await github({ owner: "some", name: "subnet", ref: "" }, RULES, { ...hub(answers), ...options });
  assert.equal(got.files[0].bytes.length, 3);
  assert.equal(pauses.length, 2);
  assert.ok(pauses[1] > pauses[0]);
  answers[`${RAW}/miner.py`] = slow();
  await assert.rejects(github({ owner: "some", name: "subnet", ref: "" }, RULES, { ...hub(answers), pause: NOW }),
    says(/miner\.py.*429/s));
});

test("when one file fails, the others are not downloaded any more", async () => {
  const many = Array.from({ length: 200 }, (_, n) => `${n}.py`);
  const { asked, fetch } = hub({
    [`${API}/some/subnet/commits?per_page=1`]: commit(),
    [`${API}/some/subnet/git/trees/7ree?recursive=1`]: { truncated: false, tree: many.map((path) => blob(path)) },
    ...Object.fromEntries(many.slice(1).map((path) => [`${RAW}/${path}`, "one"])),
  });
  const rules = { ...RULES, count: 1000, all: 1000 };
  await assert.rejects(github({ owner: "some", name: "subnet", ref: "" }, rules, { fetch, pause: NOW }), says(/0\.py \(404\)/));
  const before = asked.length;
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(asked.length, before);
  assert.ok(before < 150, `${before} questions`);
});

test("a check that is no longer wanted stops", async () => {
  const stop = new AbortController();
  const { asked, fetch } = hub({ [`${API}/some/subnet/commits?per_page=1`]: commit() });
  const stopped = async (url, { signal }) => { const answer = await fetch(url); stop.abort(); signal.throwIfAborted(); return answer; };
  await assert.rejects(github({ owner: "some", name: "subnet", ref: "" }, RULES, { fetch: stopped, signal: stop.signal, pause: NOW }),
    { name: "AbortError" });
  assert.equal(asked.length, 1);
});

test("a folder of this computer gives the same", async () => {
  const file = (path, text, lastModified = 5) =>
    Object.assign(new Blob([text]), { webkitRelativePath: `subnet/${path}`, name: path.split("/").at(-1), lastModified });
  const got = await folder([
    file("neurons/miner.py", "one"), file("logo.png", "x"), file("node_modules/x/a.js", "x"), file(".git/config", "x"),
    file("data/big.json", "x".repeat(101)), file("README.md", "two", 9),
  ], RULES);
  assert.deepEqual(got.files.map(({ path, bytes }) => [path, bytes?.length]),
    [["neurons/miner.py", 3], ["logo.png", undefined], ["data/big.json", undefined], ["README.md", 3]]);
  assert.equal(got.name, "subnet");
  assert.equal(got.time, 9);
  assert.equal(got.lines, "");
  assert.deepEqual(got.large, ["data/big.json"]);
  await assert.rejects(folder([], RULES), says(/no files/));
});
