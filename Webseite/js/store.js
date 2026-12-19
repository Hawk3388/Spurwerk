"use strict";
// Die Sitzung bleibt nur in diesem Browser (IndexedDB). Nichts wird an einen Server geschickt.
(function (root) {
  // Der Name stammt aus der Zeit als Spurwerk Web und bleibt, damit offene Sitzungen erhalten bleiben.
  const NAME = "spurwerk-web", VERSION = 1;
  let opening = null;
  const saved = new Set();

  function open() {
    if (!opening) {
      opening = new Promise((resolve, reject) => {
        if (!root.indexedDB) { reject(new Error("Der Browser kann keine Sitzung speichern.")); return; }
        const request = indexedDB.open(NAME, VERSION);
        request.onupgradeneeded = () => {
          const db = request.result;
          if (!db.objectStoreNames.contains("assets")) db.createObjectStore("assets", { keyPath: "id" });
          if (!db.objectStoreNames.contains("meta")) db.createObjectStore("meta");
        };
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
    }
    return opening;
  }

  function done(tx) {
    return new Promise((resolve, reject) => {
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error || new Error("Speichern abgebrochen."));
    });
  }

  const ask = request => new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });

  /** Write new assets once, then the project state. */
  async function save(state, assets) {
    const db = await open();
    const tx = db.transaction(["assets", "meta"], "readwrite");
    const store = tx.objectStore("assets");
    const fresh = [];
    for (const t of state.tracks) {
      for (const id of root.SW.model.assetIds(t)) {
        if (!saved.has(id) && assets.has(id)) {
          const a = assets.get(id);
          store.put({ id: a.id, channels: a.channels });
          saved.add(a.id);
          fresh.push(a.id);
        }
      }
    }
    tx.objectStore("meta").put(state, "session");
    try {
      await done(tx);
    } catch (error) {
      for (const id of fresh) saved.delete(id);
      throw error;
    }
  }

  async function load() {
    const db = await open();
    const tx = db.transaction(["assets", "meta"], "readonly");
    const state = await ask(tx.objectStore("meta").get("session"));
    if (!state || !state.tracks || !state.tracks.length) return null;
    const ids = new Set();
    for (const t of state.tracks) for (const id of root.SW.model.assetIds(Object.assign({ clips: [] }, t))) ids.add(id);
    const assets = [];
    for (const id of ids) {
      const record = await ask(tx.objectStore("assets").get(id));
      if (!record) throw new Error("Eine Aufnahme der letzten Sitzung fehlt.");
      assets.push(record);
      saved.add(id);
    }
    return { state, assets };
  }

  /** Remove recordings that the current session no longer uses. */
  async function prune(keep) {
    const db = await open();
    const tx = db.transaction("assets", "readwrite");
    const store = tx.objectStore("assets");
    const keys = await ask(store.getAllKeys());
    for (const key of keys) {
      if (!keep.has(key)) { store.delete(key); saved.delete(key); }
    }
    await done(tx);
  }

  async function clear() {
    const db = await open();
    const tx = db.transaction(["assets", "meta"], "readwrite");
    tx.objectStore("assets").clear();
    tx.objectStore("meta").clear();
    saved.clear();
    await done(tx);
  }

  async function settings(value) {
    const db = await open();
    const tx = db.transaction("meta", value === undefined ? "readonly" : "readwrite");
    if (value === undefined) return (await ask(tx.objectStore("meta").get("settings"))) || {};
    tx.objectStore("meta").put(value, "settings");
    await done(tx);
    return value;
  }

  root.SW.store = { save, load, prune, clear, settings };
})(window);
