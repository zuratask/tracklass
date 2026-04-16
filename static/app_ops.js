/**
 * Operational UI on /app: v1 poll, class, attendance (uses GVAuth.authorizedFetch).
 */
(function (global) {
  var POLL_MS = 2500;
  var _pollTimer = null;
  var _opsBusy = 0;
  var _lastPollData = null;

  function byId(id) {
    return document.getElementById(id);
  }

  function sym(v) {
    return v === null || v === undefined ? "—" : String(v);
  }

  function userRole() {
    return String((GVAuth.getUser() && GVAuth.getUser().role) || "").toLowerCase();
  }

  function canMutate() {
    var r = userRole();
    return r === "instructor" || r === "admin";
  }

  function isViewer() {
    return userRole() === "viewer";
  }

  function toast(msg, variant) {
    if (GVAuth.showToast) GVAuth.showToast(msg, { variant: variant || "neutral" });
  }

  function mutationHeaders() {
    var h = {};
    var m = document.querySelector('meta[name="gv-receiver-mutation-token"]');
    if (m && m.getAttribute("content")) {
      h["X-GV-Receiver-Mutation-Token"] = m.getAttribute("content");
    }
    return h;
  }

  function setPollStatus(msg) {
    var el = byId("poll-status-line");
    if (el) el.textContent = msg;
  }

  function touchLastUpdated() {
    var el = byId("live-last-updated");
    if (!el) return;
    var t = new Date();
    el.textContent =
      "Last updated " +
      t.toLocaleTimeString(undefined, {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      }) +
      ".";
  }

  function setOpsBusy(delta) {
    _opsBusy += delta;
    if (_opsBusy < 0) _opsBusy = 0;
    var on = _opsBusy > 0;
    var live = byId("panel-live");
    if (live) live.setAttribute("aria-busy", on ? "true" : "false");
    var rf = byId("btn-refresh-live");
    if (rf) rf.disabled = on;
    var cr = byId("btn-create-class");
    if (cr) cr.disabled = on;
    var pick = byId("att-class-pick");
    if (pick) pick.disabled = on;
    var bs = byId("btn-att-start");
    var be = byId("btn-att-end");
    if (on) {
      if (bs) bs.disabled = true;
      if (be) be.disabled = true;
    } else if (_lastPollData) {
      renderLive(_lastPollData);
    }
  }

  function showOpsErr(msg) {
    var el = byId("ops-err");
    if (!el) return;
    if (!msg) {
      el.textContent = "";
      el.classList.remove("visible");
      return;
    }
    el.textContent = msg;
    el.classList.add("visible");
  }

  function clearClassFormErr() {
    var e = byId("class-form-err");
    if (e) {
      e.textContent = "";
      e.classList.remove("visible");
    }
    ["class-name", "class-start", "class-end"].forEach(function (id) {
      var inp = byId(id);
      if (inp) inp.classList.remove("input-invalid");
    });
  }

  function showClassFormErr(msg, invalidFieldId) {
    clearClassFormErr();
    var e = byId("class-form-err");
    if (e) {
      e.textContent = msg;
      e.classList.add("visible");
    }
    if (invalidFieldId) {
      var inp = byId(invalidFieldId);
      if (inp) inp.classList.add("input-invalid");
    }
  }

  function validateClassForm(name, st, en) {
    if (!name) {
      showClassFormErr("Enter a class name.", "class-name");
      return false;
    }
    if (!st) {
      showClassFormErr("Enter a start time.", "class-start");
      return false;
    }
    if (!en) {
      showClassFormErr("Enter an end time.", "class-end");
      return false;
    }
    if (st >= en) {
      showClassFormErr("End time must be strictly after start time (compare as strings, same as the server).", "class-end");
      return false;
    }
    clearClassFormErr();
    return true;
  }

  function postV1Mutate(path, body) {
    setOpsBusy(1);
    var headers = Object.assign(
      { "Content-Type": "application/json" },
      mutationHeaders()
    );
    return GVAuth.authorizedFetch(path, {
      method: "POST",
      headers: headers,
      body: JSON.stringify(body),
    })
      .then(function (r) {
        return r.json().then(function (j) {
          return { r: r, j: j };
        });
      })
      .finally(function () {
        setOpsBusy(-1);
      });
  }

  function errFromV1(j) {
    if (!j || !j.error) return "Request failed.";
    var c = j.error.code || "";
    if (c === "forbidden") return "Not allowed (check role or mutation token).";
    if (c === "bad_json") return "Invalid JSON.";
    if (c === "unknown_action") return "Unknown action.";
    if (c === "name_start_and_end_required") return "Name, start, and end time are required.";
    if (c === "end_must_be_after_start") return "End time must be after start time.";
    return c.replace(/_/g, " ");
  }

  function applyRoleVisibility() {
    var mut = byId("classes-mutate");
    var att = byId("attendance-mutate");
    var n1 = byId("viewer-classes-note");
    var n2 = byId("viewer-att-note");
    var m = canMutate();
    if (mut) mut.style.display = m ? "block" : "none";
    if (att) att.style.display = m ? "block" : "none";
    if (n1) n1.style.display = isViewer() ? "block" : "none";
    if (n2) n2.style.display = isViewer() ? "block" : "none";
  }

  function renderLive(d) {
    if (!d) return;
    function set(id, val) {
      var el = byId(id);
      if (el) el.textContent = sym(val);
    }
    set("live-entry", d.entry);
    set("live-exit", d.exit);
    set("live-stay", d.stay);
    var c = d.class || {};
    set("live-class-present", c.present);
    set("live-class-arrived", c.arrived);
    set("live-class-departed", c.departed);
    var s = d.session || {};
    set("live-sess-active", s.active ? "Yes" : "No");
    set("live-sess-started", s.started_at);
    set("live-sess-linked", s.linked_to_class ? "Yes" : "No");
    set("live-sess-class-id", s.class_id);
    var cam = d.camera || {};
    set("live-cam-age", cam.age_seconds != null ? cam.age_seconds + " s" : "—");
    set("live-cam-stale", cam.stale ? "Yes" : "No");
    var sch = d.schedule || {};
    set("live-sched-now", sch.now);
    set("live-sched-tz", sch.tz);
    var active = !!s.active;
    var bs = byId("btn-att-start");
    var be = byId("btn-att-end");
    if (bs && canMutate()) bs.disabled = active || _opsBusy > 0;
    if (be && canMutate()) be.disabled = !active || _opsBusy > 0;
  }

  function fillClassPick(select, classes) {
    if (!select) return;
    var cur = select.value;
    select.innerHTML =
      '<option value="">Generic session (no class card)</option>' +
      (classes || [])
        .map(function (c) {
          var id = String(c.id || "");
          var label = esc(String(c.name || id || "class"));
          return '<option value="' + id + '">' + label + "</option>";
        })
        .join("");
    if (cur && Array.prototype.some.call(select.options, function (o) { return o.value === cur; })) {
      select.value = cur;
    }
  }

  function renderClassesRows(classes) {
    var tbody = byId("classes-tbody");
    if (!tbody) return;
    var rows = classes || [];
    if (!rows.length) {
      tbody.innerHTML =
        '<tr><td colspan="4" class="empty-cell">No class cards yet. Add one above (if your role allows).</td></tr>';
      return;
    }
    tbody.innerHTML = rows
      .map(function (c) {
        var id = String(c.id || "");
        var delBtn = canMutate()
          ? '<button type="button" class="btn-sm btn-warn" data-act="del-class" data-id="' +
            id +
            '"' +
            (_opsBusy > 0 ? " disabled" : "") +
            ">Delete</button>"
          : "";
        return (
          "<tr>" +
          "<td>" +
          esc(c.name) +
          "</td>" +
          "<td>" +
          esc(c.start_time) +
          "</td>" +
          "<td>" +
          esc(c.end_time) +
          "</td>" +
          '<td class="td-actions">' +
          delBtn +
          "</td>" +
          "</tr>"
        );
      })
      .join("");
  }

  function esc(s) {
    var d = document.createElement("div");
    d.textContent = s == null ? "" : String(s);
    return d.innerHTML;
  }

  function loadPoll(isManual) {
    setOpsBusy(1);
    if (isManual) setPollStatus("Refreshing…");
    return GVAuth.authorizedFetch("/api/v1/poll", { method: "GET", cache: "no-store" })
      .then(function (r) {
        return r.json().then(function (j) {
          return { r: r, j: j };
        });
      })
      .then(function (o) {
        if (!o.j.ok) {
          showOpsErr(errFromV1(o.j));
          setPollStatus("Could not load live data (see error above).");
          return null;
        }
        showOpsErr("");
        setPollStatus("Live data OK.");
        var d = o.j.data || {};
        _lastPollData = d;
        renderLive(d);
        var classes = d.classes || [];
        renderClassesRows(classes);
        fillClassPick(byId("att-class-pick"), classes);
        touchLastUpdated();
        if (isManual) toast("Live data refreshed.", "ok");
        return d;
      })
      .catch(function () {
        showOpsErr("Network error loading poll.");
        setPollStatus("Network error — will retry on the next auto-refresh.");
        return null;
      })
      .finally(function () {
        setOpsBusy(-1);
      });
  }

  function wireClassForm() {
    var form = byId("form-create-class");
    if (!form) return;
    ["class-name", "class-start", "class-end"].forEach(function (id) {
      var inp = byId(id);
      if (inp) {
        inp.addEventListener("input", clearClassFormErr);
        inp.addEventListener("change", clearClassFormErr);
      }
    });
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      if (!canMutate()) return;
      var name = (byId("class-name").value || "").trim();
      var st = (byId("class-start").value || "").trim();
      var en = (byId("class-end").value || "").trim();
      if (!validateClassForm(name, st, en)) return;
      var btn = byId("btn-create-class");
      if (btn) btn.disabled = true;
      postV1Mutate("/api/v1/class", {
        action: "create",
        name: name,
        start_time: st,
        end_time: en,
      })
        .then(function (o) {
          if (!o.j.ok) {
            showOpsErr(errFromV1(o.j));
            showClassFormErr(errFromV1(o.j), null);
            return;
          }
          clearClassFormErr();
          byId("class-name").value = "";
          byId("class-start").value = "";
          byId("class-end").value = "";
          toast("Class saved.", "ok");
          return loadPoll(false);
        })
        .catch(function () {
          showOpsErr("Network error.");
        })
        .then(function () {
          if (btn) btn.disabled = false;
        });
    });
  }

  function wireClassTable() {
    var wrap = byId("classes-table-wrap");
    if (!wrap) return;
    wrap.addEventListener("click", function (ev) {
      var t = ev.target;
      if (!t || !t.getAttribute) return;
      if (t.getAttribute("data-act") !== "del-class") return;
      var id = t.getAttribute("data-id");
      if (!id || !canMutate()) return;
      var row = t.closest("tr");
      var label = row && row.cells[0] ? row.cells[0].textContent.trim() : "this class";
      if (
        !window.confirm(
          "Permanently delete the class card \"" +
            label +
            "\" from the schedule?\n\nThis cannot be undone."
        )
      ) {
        return;
      }
      postV1Mutate("/api/v1/class", { action: "delete", id: id })
        .then(function (o) {
          if (!o.j.ok) showOpsErr(errFromV1(o.j));
          else {
            toast("Class deleted.", "neutral");
            return loadPoll(false);
          }
        })
        .catch(function () {
          showOpsErr("Network error.");
        });
    });
  }

  function wireAttendance() {
    var bStart = byId("btn-att-start");
    var bEnd = byId("btn-att-end");
    if (bStart) {
      bStart.addEventListener("click", function () {
        if (!canMutate()) return;
        var sel = byId("att-class-pick");
        var cid = sel && sel.value ? String(sel.value).trim() : "";
        var body = { action: "start" };
        if (cid) body.class_id = cid;
        var msg = cid
          ? "Start attendance linked to the selected class card?"
          : "Start a new attendance session (not linked to a class card)?";
        if (!window.confirm(msg)) return;
        postV1Mutate("/api/v1/attendance", body)
          .then(function (o) {
            if (!o.j.ok) showOpsErr(errFromV1(o.j));
            else {
              toast("Attendance started.", "ok");
              return loadPoll(false);
            }
          })
          .catch(function () {
            showOpsErr("Network error.");
          });
      });
    }
    if (bEnd) {
      bEnd.addEventListener("click", function () {
        if (!canMutate()) return;
        if (
          !window.confirm(
            "End the active attendance session now?\n\nCounts stay as-is until you start again."
          )
        ) {
          return;
        }
        postV1Mutate("/api/v1/attendance", { action: "end" })
          .then(function (o) {
            if (!o.j.ok) showOpsErr(errFromV1(o.j));
            else {
              toast("Attendance ended.", "ok");
              return loadPoll(false);
            }
          })
          .catch(function () {
            showOpsErr("Network error.");
          });
      });
    }
  }

  function init() {
    applyRoleVisibility();
    var tbody = byId("classes-tbody");
    if (tbody) {
      tbody.innerHTML =
        '<tr><td colspan="4" class="empty-cell">Loading class list…</td></tr>';
    }
    var btn = byId("btn-refresh-live");
    if (btn) {
      btn.addEventListener("click", function () {
        loadPoll(true);
      });
    }
    wireClassForm();
    wireClassTable();
    wireAttendance();
    loadPoll(false);
    if (_pollTimer) window.clearInterval(_pollTimer);
    _pollTimer = window.setInterval(function () {
      loadPoll(false);
    }, POLL_MS);
  }

  global.GVAppOps = { init: init, loadPoll: loadPoll };
})(typeof window !== "undefined" ? window : this);
