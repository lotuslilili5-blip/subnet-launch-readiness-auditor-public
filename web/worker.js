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

/** One check. The page hears `step` before each step, then `answer`, `refused` (with the reason) or `failed`. */
onmessage = async ({ data: { name, files, time, zip } }) => {
  postMessage({ step: "python" });
  try {
    const { py, job } = await python;
    py.runPython('import shutil; shutil.rmtree("/work", ignore_errors=True)');
    let folder = `/work/${name.split("/").at(-1)}`; // the tool knows a repository by the name of its folder
    py.FS.mkdirTree(folder);
    if (zip) folder = String(job.unzip(py.toPy(zip), folder));
    else for (const file of files) write(py.FS, `${folder}/${file.path}`, file, time);
    postMessage({ answer: job.answer(folder, (step) => postMessage({ step })) });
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
