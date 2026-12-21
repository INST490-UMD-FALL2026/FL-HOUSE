(function () {
  var base = new URL("./", document.currentScript.src);
  var realFetch = window.fetch.bind(window);
  var worker = null;
  var seq = 0;
  var waiting = new Map();
  var index = null;

  function apiKey(input) {
    var raw = typeof input === "string" || input instanceof URL ? String(input) : input && input.url;
    if (!raw) return null;
    var url = new URL(raw, window.location.href);
    if (url.origin !== window.location.origin || url.pathname.indexOf("/api/") !== 0) return null;
    return url.pathname + url.search;
  }

  function startWorker() {
    if (worker) return worker;
    worker = new Worker(new URL("runtime/api-worker.mjs", base), { type: "module" });
    worker.onmessage = function (event) {
      var reply = event.data;
      var entry = waiting.get(reply.id);
      if (!entry) return;
      waiting.delete(reply.id);
      if (reply.error) {
        entry.resolve(new Response(JSON.stringify({ detail: reply.error }), { status: 503, headers: { "content-type": "application/json" } }));
      } else {
        entry.resolve(new Response(reply.body, { status: reply.status, headers: reply.headers }));
      }
    };
    return worker;
  }

  function viaWorker(key, signal) {
    return new Promise(function (resolve, reject) {
      var id = ++seq;
      waiting.set(id, { resolve: resolve });
      if (signal) {
        signal.addEventListener("abort", function () {
          if (waiting.delete(id)) reject(signal.reason || new DOMException("Aborted", "AbortError"));
        });
      }
      startWorker().postMessage({ id: id, key: key });
    });
  }

  async function answer(key, signal) {
    if (!index) index = realFetch(new URL("runtime/precomputed.json", base)).then(function (r) { return r.json(); });
    var known = (await index)[key];
    if (known) {
      var r = await realFetch(new URL("runtime/precomputed/" + known.file, base), { signal: signal });
      return new Response(await r.arrayBuffer(), { status: known.status, headers: { "content-type": known.type } });
    }
    return viaWorker(key, signal);
  }

  window.fetch = function (input, init) {
    var key = apiKey(input);
    if (!key) return realFetch(input, init);
    var signal = (init && init.signal) || (input && input.signal) || undefined;
    if (signal && signal.aborted) return Promise.reject(signal.reason || new DOMException("Aborted", "AbortError"));
    return answer(key, signal);
  };

  document.addEventListener(
    "click",
    function (event) {
      var link = event.target && event.target.closest ? event.target.closest("a[href]") : null;
      if (!link) return;
      var key = apiKey(link.getAttribute("href"));
      if (!key) return;
      event.preventDefault();
      answer(key).then(async function (response) {
        var blob = await response.blob();
        var disposition = response.headers.get("content-disposition") || "";
        var match = /filename="?([^";]+)"?/.exec(disposition);
        var name = match ? match[1] : key.split("?")[0].split("/").pop();
        var a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = name;
        document.body.appendChild(a);
        a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
      });
    },
    true,
  );
})();
