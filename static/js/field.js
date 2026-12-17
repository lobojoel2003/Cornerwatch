/* Offline field form.
 *
 * Observations are written to an IndexedDB outbox first and uploaded when the device is
 * online. Every observation carries a client UUID, so a retried upload is stored once on
 * the server. Photos are kept as Blobs until they are sent.
 */
(function () {
  "use strict";

  var DB_NAME = "cornerwatch";
  var STORE = "outbox";
  var FIELD_CACHE = "cornerwatch-field";
  var syncing = false;

  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, function (c) {
      var r = (Math.random() * 16) | 0;
      return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
    });
  }

  function openDb() {
    return new Promise(function (resolve, reject) {
      var req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = function () {
        req.result.createObjectStore(STORE, { keyPath: "id" });
      };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { reject(req.error); };
    });
  }

  function tx(mode, fn) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var t = db.transaction(STORE, mode);
        var store = t.objectStore(STORE);
        var result = fn(store);
        t.oncomplete = function () { resolve(result && result.result !== undefined ? result.result : result); };
        t.onerror = function () { reject(t.error); };
      });
    });
  }

  function allItems() {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var req = db.transaction(STORE, "readonly").objectStore(STORE).getAll();
        req.onsuccess = function () { resolve(req.result || []); };
        req.onerror = function () { reject(req.error); };
      });
    });
  }

  function csrfToken() {
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (match) return decodeURIComponent(match[1]);
    var input = document.querySelector("input[name=csrfmiddlewaretoken]");
    return input ? input.value : "";
  }

  function serialize(form) {
    var fields = [];
    var files = [];
    new FormData(form).forEach(function (value, key) {
      if (value instanceof File) {
        if (value.size) files.push({ key: key, blob: value, name: value.name || "photo.jpg" });
      } else if (key !== "csrfmiddlewaretoken") {
        fields.push([key, value]);
      }
    });
    return { fields: fields, files: files };
  }

  function updateBanner() {
    return allItems().then(function (items) {
      var box = document.getElementById("outbox");
      var text = document.getElementById("outbox-text");
      if (!box) return items;
      var failed = items.filter(function (i) { return i.error; });
      box.classList.toggle("is-visible", items.length > 0);
      text.textContent =
        items.length +
        " observation" + (items.length === 1 ? "" : "s") +
        " saved on this device, waiting to upload" +
        (failed.length ? " (" + failed.length + " need attention: " + failed[0].error + ")" : "") + ".";
      document.querySelectorAll(".mcard").forEach(function (card) {
        var pid = card.getAttribute("data-perpetuation");
        card.classList.toggle("is-queued", items.some(function (i) { return String(i.perpetuation) === pid; }));
      });
      return items;
    });
  }

  function send(item) {
    var body = new FormData();
    item.fields.forEach(function (pair) { body.append(pair[0], pair[1]); });
    item.files.forEach(function (f) { body.append(f.key, f.blob, f.name); });
    return fetch(item.url, {
      method: "POST",
      body: body,
      credentials: "same-origin",
      headers: { Accept: "application/json", "X-CSRFToken": csrfToken() },
    }).then(function (response) {
      return response
        .json()
        .catch(function () { return {}; })
        .then(function (data) { return { response: response, data: data }; });
    });
  }

  function markCard(pid, data) {
    var card = document.querySelector('.mcard[data-perpetuation="' + pid + '"]');
    if (!card || !data || !data.status) return;
    var pill = card.querySelector("[data-status-pill]");
    if (pill) {
      pill.className = "pill pill--" + data.status;
      pill.textContent = data.statusLabel;
    }
  }

  function flush() {
    if (syncing || !navigator.onLine) return updateBanner();
    syncing = true;
    return allItems()
      .then(function (items) {
        return items.reduce(function (chain, item) {
          return chain.then(function (keepGoing) {
            if (!keepGoing) return false;
            return send(item)
              .then(function (result) {
                var status = result.response.status;
                if (status === 200 || status === 201) {
                  markCard(item.perpetuation, result.data);
                  return tx("readwrite", function (store) { store.delete(item.id); }).then(function () { return true; });
                }
                if (status === 401 || status === 403 || result.response.redirected) {
                  item.error = "sign in again to upload";
                  return tx("readwrite", function (store) { store.put(item); }).then(function () { return false; });
                }
                item.error = (result.data && result.data.error) || "the server rejected it (" + status + ")";
                return tx("readwrite", function (store) { store.put(item); }).then(function () { return true; });
              })
              .catch(function () { return false; }); // network failure: stop and retry later
          });
        }, Promise.resolve(true));
      })
      .finally(function () {
        syncing = false;
        return updateBanner();
      });
  }

  function enqueue(form) {
    var payload = serialize(form);
    var id = uuid();
    payload.fields = payload.fields.filter(function (pair) { return pair[0] !== "client_uuid"; });
    payload.fields.push(["client_uuid", id]);
    var item = {
      id: id,
      url: form.getAttribute("action"),
      perpetuation: form.closest(".mcard").getAttribute("data-perpetuation"),
      fields: payload.fields,
      files: payload.files,
      createdAt: new Date().toISOString(),
    };
    return tx("readwrite", function (store) { store.put(item); }).then(function () { return item; });
  }

  function remember(form) {
    form.querySelectorAll("[data-remember]").forEach(function (input) {
      try { localStorage.setItem("cw." + input.getAttribute("data-remember"), input.value); } catch (e) { /* private mode */ }
    });
  }

  function restore() {
    document.querySelectorAll("[data-remember]").forEach(function (input) {
      try {
        var saved = localStorage.getItem("cw." + input.getAttribute("data-remember"));
        if (saved) input.value = saved;
      } catch (e) { /* ignore */ }
    });
  }

  document.querySelectorAll("form[data-offline-form]").forEach(function (form) {
    if (!("indexedDB" in window)) return; // plain form post still works
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var status = form.querySelector("[data-form-status]");
      var button = form.querySelector("button[type=submit]");
      button.disabled = true;
      remember(form);
      enqueue(form)
        .then(function () {
          status.textContent = navigator.onLine ? "Uploading…" : "Saved on this device. It will upload when you are back online.";
          form.reset();
          restore();
          form.closest("details").open = false;
          return flush();
        })
        .then(function (items) {
          var pending = (items || []).length;
          status.textContent = pending ? "Saved on this device; upload pending." : "Saved.";
        })
        .catch(function (err) {
          status.textContent = "Could not save: " + err;
        })
        .finally(function () { button.disabled = false; });
    });
  });

  document.querySelectorAll("[data-add-tie]").forEach(function (button) {
    button.addEventListener("click", function () {
      var rows = button.parentElement.querySelector("[data-tie-rows]");
      var clone = rows.lastElementChild.cloneNode(true);
      clone.querySelectorAll("input").forEach(function (i) { i.value = ""; });
      rows.appendChild(clone);
      clone.querySelector("input").focus();
    });
  });

  document.querySelectorAll("[data-copy]").forEach(function (button) {
    button.addEventListener("click", function () {
      var text = button.getAttribute("data-copy");
      if (navigator.clipboard) navigator.clipboard.writeText(text).then(function () { button.textContent = "Copied"; });
    });
  });

  var saveButton = document.getElementById("save-offline");
  if (saveButton) {
    saveButton.addEventListener("click", function () {
      if (!("caches" in window)) {
        saveButton.textContent = "Offline storage unavailable";
        return;
      }
      var urls = saveButton.getAttribute("data-urls").split(" ").filter(Boolean);
      saveButton.disabled = true;
      saveButton.textContent = "Saving…";
      caches
        .open(FIELD_CACHE)
        .then(function (cache) {
          return Promise.all(
            urls.map(function (url) {
              return fetch(url, { credentials: "same-origin" }).then(function (r) { if (r.ok) return cache.put(url, r); });
            })
          );
        })
        .then(function () { saveButton.textContent = "Saved for offline ✓"; })
        .catch(function () { saveButton.textContent = "Some files could not be saved"; })
        .finally(function () { saveButton.disabled = false; });
    });
  }

  var syncButton = document.getElementById("outbox-sync");
  if (syncButton) syncButton.addEventListener("click", function () { flush(); });

  window.addEventListener("online", function () { flush(); });
  restore();
  if ("indexedDB" in window) {
    flush();
    setInterval(function () { if (navigator.onLine) flush(); }, 60000);
  }
  window.cornerwatchOutbox = { flush: flush, items: allItems };
})();
