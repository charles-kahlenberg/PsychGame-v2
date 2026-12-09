// Keeps every log batch ClickLogger sends until the worker acknowledges it.
// When the page is hidden or closed, it has the game bundle up whatever it
// hasn't sent yet, then hands all unacknowledged batches to sendBeacon, which
// the browser delivers even after the page is gone. Lives outside the game,
// so it still works if Unity itself has crashed. The worker skips a batchId it
// already saved, so sending a batch twice is harmless.
//
// Each batch is also kept in localStorage until acknowledged, so batches that
// never got through (wifi out when the tab closed, browser crash) are sent the
// next time the game loads in this browser.
mergeInto(LibraryManager.library, {
  LogOutbox_Init: function (urlPtr) {
    if (window.psychLogOutbox) return;
    var box = (window.psychLogOutbox = { url: UTF8ToString(urlPtr), pending: {}, prefix: "psychLogBatch:" });

    function sendAll() {
      try {
        SendMessage("ClickLogger", "FlushForPageHide"); // synchronous: adds its batch to box.pending
      } catch (e) {} // Unity crashed: still send what's already here
      for (var id in box.pending) {
        // text/plain needs no CORS preflight, which an unloading page can't wait for.
        navigator.sendBeacon(box.url, new Blob([box.pending[id]], { type: "text/plain" }));
      }
    }

    window.addEventListener("pagehide", sendAll);
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "hidden") sendAll();
    });

    // Leftovers from an earlier page. If this send fails too they stay in
    // pending (beaconed on close) and in storage (tried again next load).
    try {
      for (var i = localStorage.length - 1; i >= 0; i--) {
        var key = localStorage.key(i);
        if (key && key.indexOf(box.prefix) === 0) box.pending[key.slice(box.prefix.length)] = localStorage.getItem(key);
      }
    } catch (e) {} // storage blocked: nothing to resend
    Object.keys(box.pending).forEach(function (id) {
      fetch(box.url, { method: "POST", body: box.pending[id], headers: { "Content-Type": "text/plain" } })
        .then(function (r) {
          if (r.status >= 500) return; // server trouble: try again later; a 4xx would never succeed
          delete box.pending[id];
          try { localStorage.removeItem(box.prefix + id); } catch (e) {}
        })
        .catch(function () {});
    });
  },

  LogOutbox_Add: function (idPtr, jsonPtr) {
    var box = window.psychLogOutbox;
    if (!box) return;
    var id = UTF8ToString(idPtr), json = UTF8ToString(jsonPtr);
    box.pending[id] = json;
    try { localStorage.setItem(box.prefix + id, json); } catch (e) {} // full or blocked: memory still has it
  },

  LogOutbox_Ack: function (idPtr) {
    var box = window.psychLogOutbox;
    if (!box) return;
    var id = UTF8ToString(idPtr);
    delete box.pending[id];
    try { localStorage.removeItem(box.prefix + id); } catch (e) {}
  },
});
