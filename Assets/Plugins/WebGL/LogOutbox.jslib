// Keeps every log batch ClickLogger sends until the worker acknowledges it.
// When the page is hidden or closed, it has the game bundle up whatever it
// hasn't sent yet, then hands all unacknowledged batches to sendBeacon, which
// the browser delivers even after the page is gone. Lives outside the game,
// so it still works if Unity itself has crashed. The worker skips a batchId it
// already saved, so sending a batch twice is harmless.
mergeInto(LibraryManager.library, {
  LogOutbox_Init: function (urlPtr) {
    if (window.psychLogOutbox) return;
    var box = (window.psychLogOutbox = { url: UTF8ToString(urlPtr), pending: {} });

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
  },

  LogOutbox_Add: function (idPtr, jsonPtr) {
    if (window.psychLogOutbox) window.psychLogOutbox.pending[UTF8ToString(idPtr)] = UTF8ToString(jsonPtr);
  },

  LogOutbox_Ack: function (idPtr) {
    if (window.psychLogOutbox) delete window.psychLogOutbox.pending[UTF8ToString(idPtr)];
  },
});
