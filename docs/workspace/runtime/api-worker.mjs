import { loadPyodide } from "./pyodide/pyodide.mjs";

const here = new URL("./", import.meta.url);
const loaded = new Set();
let manifest = null;
let python = null;
let starting = null;
let handle = null;

async function readFile(name) {
  const gz = manifest.gzip.includes(name);
  const response = await fetch(new URL("files/" + name + (gz ? ".gz" : ""), here));
  if (!response.ok) throw new Error("A data file is missing: " + name);
  let bytes = new Uint8Array(await response.arrayBuffer());
  if (gz && bytes[0] === 0x1f && bytes[1] === 0x8b) {
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
    bytes = new Uint8Array(await new Response(stream).arrayBuffer());
  }
  return bytes;
}

async function put(names) {
  const missing = names.filter((name) => !loaded.has(name));
  const files = await Promise.all(missing.map(readFile));
  missing.forEach((name, i) => {
    if (loaded.has(name)) return;
    const path = "/site/" + name;
    python.FS.mkdirTree(path.slice(0, path.lastIndexOf("/")));
    python.FS.writeFile(path, files[i]);
    loaded.add(name);
  });
}

async function start() {
  manifest = await (await fetch(new URL("manifest.json", here))).json();
  python = await loadPyodide({ indexURL: new URL("pyodide/", here).href });
  await python.loadPackage(["fastapi", "pydantic"]);
  await put(manifest.startup);
  python.runPython("import os, sys\nsys.path.insert(0, '/site')\nos.chdir('/site')");
  await python.runPythonAsync(
    "import asgi_call\nasgi_call._no_threads()\nimport site_api\n" +
      "async def handle(key):\n    status, headers, body = await asgi_call.call(site_api.app, key)\n    return status, headers, body\n",
  );
  handle = python.globals.get("handle");
}

function filesFor(key) {
  const path = key.split("?")[0];
  const names = [];
  for (const group of manifest.groups) if (path.startsWith(group.prefix)) names.push(...group.files);
  return names;
}

async function run(key) {
  const result = await handle(key);
  const [status, headers, body] = result.toJs({ create_pyproxies: false });
  result.destroy();
  return { status, headers, body };
}

self.onmessage = async (event) => {
  const { id, key } = event.data;
  try {
    starting ??= start();
    await starting;
    await put(filesFor(key));
    let reply = await run(key);
    if (reply.status >= 500) {
      await put(manifest.all);
      reply = await run(key);
    }
    const body = new Uint8Array(reply.body).slice();
    self.postMessage({ id, status: reply.status, headers: reply.headers, body: body.buffer }, [body.buffer]);
  } catch (error) {
    self.postMessage({ id, error: "The data could not be loaded. " + (error && error.message ? error.message : String(error)) });
  }
};
