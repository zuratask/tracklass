(function () {
  var pollMs = 1000;
  function classApiHeaders() {
    var h = { "Content-Type": "application/json" };
    var m = document.querySelector('meta[name="gv-receiver-mutation-token"]');
    if (m && m.getAttribute("content")) {
      h["X-GV-Receiver-Mutation-Token"] = m.getAttribute("content");
    }
    return h;
  }
  function postAttendance(action, classId) {
    var body = { action: action };
    if (classId) body.class_id = classId;
    fetch("/api/attendance", {
      method: "POST",
      headers: classApiHeaders(),
      body: JSON.stringify(body),
    })
      .then(function (r) {
        return r.json().then(function (j) {
          if (!r.ok) {
            if (j && j.error === "forbidden")
              window.alert("Not authorized to change attendance.");
            return;
          }
          if (j && j.ok) tick();
        });
      })
      .catch(function () {
        window.alert("Attendance request failed.");
      });
  }
  function sym(v) { return v === null || v === undefined ? "—" : String(v); }
  function setTotals(prefix, t) {
    var e = document.getElementById(prefix + "-entry");
    var x = document.getElementById(prefix + "-exit");
    var s = document.getElementById(prefix + "-stay");
    if (e) e.textContent = sym(t.entry);
    if (x) x.textContent = sym(t.exit);
    if (s) s.textContent = sym(t.stay);
  }
  function setClass(c) {
    var a = document.getElementById("class-present");
    var b = document.getElementById("class-arrived");
    var d = document.getElementById("class-departed");
    var t = document.getElementById("class-attended");
    if (a) a.textContent = c.present;
    if (b) b.textContent = c.arrived;
    if (d) d.textContent = c.departed;
    if (t) {
      t.textContent =
        c.arrived != null && c.arrived !== undefined ? String(c.arrived) : "—";
    }
  }
  function _savedRowMatchesCard(row, cardId, cardName) {
    if (!row) return false;
    if (row.class_id != null && row.class_id !== undefined && cardId) {
      if (String(row.class_id) === String(cardId)) return true;
    }
    var sn = (row.class_name && String(row.class_name).trim()) || "";
    var cn = (cardName && String(cardName).trim()) || "";
    if (sn && cn && sn === cn) return true;
    return false;
  }
  function _firstSavedForCard(savedRows, cardId, cardName) {
    if (!savedRows || !savedRows.length) return null;
    for (var i = 0; i < savedRows.length; i++) {
      if (_savedRowMatchesCard(savedRows[i], cardId, cardName)) return savedRows[i];
    }
    return null;
  }
  function appendUserCardLiveSaved(
    card,
    classStats,
    savedRows,
    sessionActive,
    session,
    cardId,
    cardName
  ) {
    var sid =
      session && session.class_id != null && session.class_id !== undefined
        ? String(session.class_id)
        : "";
    var liveThis =
      !!(sessionActive && sid && cardId && String(cardId) === sid);
    var rowForCard = _firstSavedForCard(savedRows, cardId, cardName);
    var savedThis = !!rowForCard;
    var cs = classStats || {};
    var met = document.createElement("div");
    met.className = "card-user-metrics";
    [["Present", "present"], ["Arrived", "arrived"], ["Departed", "departed"]].forEach(function (pair) {
      var row = document.createElement("div");
      row.className = "row row-user-metric";
      var v;
      if (liveThis) {
        v = cs[pair[1]];
      } else if (savedThis && rowForCard) {
        v = rowForCard[pair[1]];
      } else {
        v = undefined;
      }
      row.textContent =
        pair[0] + ": " + (v != null && v !== undefined ? String(v) : "—");
      met.appendChild(row);
    });
    card.appendChild(met);
    var sv = document.createElement("div");
    sv.className = "class-user-saved";
    var h = document.createElement("div");
    h.className = "class-saved-h";
    h.textContent = liveThis ? "This class (live)" : "Last saved (this class)";
    sv.appendChild(h);
    var when = document.createElement("div");
    when.className = "class-saved-when";
    var nums = document.createElement("div");
    nums.className = "class-saved-nums";
    if (liveThis) {
      when.textContent = "Session running — numbers update with the camera.";
      nums.textContent = "End class to write a saved row.";
    } else if (!rowForCard || !savedThis) {
      when.textContent = "—";
      nums.textContent =
        "No saved snapshot for this card yet (or latest save is another class).";
    } else {
      when.textContent = rowForCard.ended_at ? String(rowForCard.ended_at) : "—";
      var p = rowForCard.present != null ? String(rowForCard.present) : "—";
      var a = rowForCard.arrived != null ? String(rowForCard.arrived) : "—";
      var d = rowForCard.departed != null ? String(rowForCard.departed) : "—";
      var att =
        rowForCard.attended != null
          ? String(rowForCard.attended)
          : rowForCard.arrived != null
            ? String(rowForCard.arrived)
            : "—";
      nums.textContent = "P " + p + " · A " + a + " · D " + d + " · Attended " + att;
    }
    sv.appendChild(when);
    sv.appendChild(nums);
    card.appendChild(sv);
  }
  function renderUserClassCards(classes, sessionActive, classStats, savedRows, session) {
    var wrap = document.getElementById("user-classes-cards");
    if (!wrap) return;
    wrap.textContent = "";
    if (!classes || !classes.length) {
      var ph = document.createElement("div");
      ph.className = "user-classes-placeholder";
      ph.textContent = "No class cards yet — use Add class card above.";
      wrap.appendChild(ph);
      return;
    }
    var sid =
      session && session.class_id != null && session.class_id !== undefined
        ? String(session.class_id)
        : "";
    classes.slice().reverse().forEach(function (c) {
      var card = document.createElement("div");
      card.className = "card card-user-class";
      card.setAttribute("aria-label", "Class: " + (c.name || ""));
      var idv = c.id || "";
      if (sessionActive && sid && idv && sid === String(idv)) {
        card.classList.add("card-user-class-live");
      }
      var ttl = document.createElement("div");
      ttl.className = "card-title";
      ttl.appendChild(document.createTextNode(c.name || "Class"));
      if (sessionActive && sid && idv && sid === String(idv)) {
        ttl.appendChild(document.createTextNode(" "));
        var pill = document.createElement("span");
        pill.className = "class-live-pill";
        pill.textContent = "LIVE";
        ttl.appendChild(pill);
      }
      var rows = document.createElement("div");
      rows.className = "card-rows";
      var r1 = document.createElement("div");
      r1.className = "row row-user-time";
      r1.textContent = "Starts: " + (c.start_time || "—");
      rows.appendChild(r1);
      var r2 = document.createElement("div");
      r2.className = "row row-user-time";
      r2.textContent = "Ends: " + (c.end_time || "—");
      rows.appendChild(r2);
      var act = document.createElement("div");
      act.className = "card-user-actions";
      if (!sessionActive && idv) {
        var sta = document.createElement("button");
        sta.type = "button";
        sta.className = "btn-start-class";
        sta.setAttribute("data-class-id", idv);
        sta.textContent = "Start now";
        act.appendChild(sta);
      } else if (sessionActive && idv) {
        var stx = document.createElement("span");
        stx.className = "btn-start-class disabled";
        stx.textContent = "Start now";
        stx.title = "A live session is already running — End class first.";
        act.appendChild(stx);
      }
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-del-class";
      btn.textContent = "Remove";
      btn.setAttribute("data-id", idv);
      act.appendChild(btn);
      card.appendChild(ttl);
      card.appendChild(rows);
      appendUserCardLiveSaved(
        card,
        classStats,
        savedRows,
        sessionActive,
        session,
        idv,
        c.name || ""
      );
      card.appendChild(act);
      wrap.appendChild(card);
    });
  }
  function setDebug(dbg) {
    var p = document.getElementById("dbg-post");
    var r = document.getElementById("dbg-parse");
    if (!p || !r) return;
    if (!dbg || !dbg.last_post) {
      p.textContent = "Last POST: —";
      r.textContent = "Parse: —";
      return;
    }
    p.textContent = "Last POST: " + dbg.last_post + " · " + dbg.last_len + " bytes";
    r.textContent = "Parse: " + (dbg.last_parse || "—");
  }
  function setSavedCard(rows) {
    var w = document.getElementById("saved-when");
    var p = document.getElementById("saved-p");
    var a = document.getElementById("saved-a");
    var d = document.getElementById("saved-d");
    var t = document.getElementById("saved-att");
    if (!w || !p || !a || !d) return;
    if (!rows || !rows.length) {
      w.textContent = "End class to keep last results here.";
      p.textContent = a.textContent = d.textContent = "—";
      if (t) t.textContent = "—";
      var cn = document.getElementById("saved-class-name");
      if (cn) { cn.textContent = ""; cn.hidden = true; }
      return;
    }
    var r = rows[0];
    w.textContent = r.ended_at ? String(r.ended_at) : "—";
    p.textContent = r.present != null ? String(r.present) : "—";
    a.textContent = r.arrived != null ? String(r.arrived) : "—";
    d.textContent = r.departed != null ? String(r.departed) : "—";
    if (t) {
      var att = r.attended != null ? r.attended : r.arrived;
      t.textContent = att != null ? String(att) : "—";
    }
    var cn2 = document.getElementById("saved-class-name");
    if (cn2) {
      var nm = r.class_name ? String(r.class_name).trim() : "";
      if (nm) {
        cn2.textContent = nm;
        cn2.hidden = false;
      } else {
        cn2.textContent = "";
        cn2.hidden = true;
      }
    }
  }
  function tick() {
    fetch("/api/poll", { cache: "no-store" })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (j) {
        if (!j) return;
        var sc = document.getElementById("schedule-clock-text");
        if (sc && j.schedule && j.schedule.now && j.schedule.tz) {
          sc.textContent = j.schedule.now + " (" + j.schedule.tz + ")";
        }
        var cw = document.getElementById("camera-stale-warn");
        if (cw) {
          if (j.camera && j.camera.stale) {
            var host = (window.location && window.location.host) || "this-server:8765";
            var age = j.camera.age_seconds;
            var ageStr =
              age != null && age !== undefined
                ? "Last camera POST was about " + Math.floor(age / 60) + " min ago."
                : "No camera POST has been recorded yet.";
            cw.hidden = false;
            cw.textContent =
              ageStr +
              " Numbers on this page can lag behind the camera. Check the device HTTP notification URL (must hit http://" +
              host +
              "/SendAlarmData) and firewall. Receiver bind: see GV_RECEIVER_LISTEN on the service.";
          } else {
            cw.hidden = true;
            cw.textContent = "";
          }
        }
        var t = { entry: j.entry, exit: j.exit, stay: j.stay };
        setTotals("room", t);
        setClass(j.class || {});
        (function (sess) {
          var el = document.getElementById("schedule-auto-hint");
          if (!el) return;
          if (sess && sess.active && sess.auto_schedule) {
            el.hidden = false;
            el.textContent =
              "This live session started automatically when the clock entered your class card window. It will end at that card end time (server clock).";
          } else if (sess && sess.active && sess.linked_to_class) {
            el.hidden = false;
            el.textContent =
              "This live session was started with Start now on a class card. It will still end at that card end time (server clock), or press End class.";
          } else {
            el.hidden = true;
            el.textContent = "";
          }
        })(j.session || {});
        setDebug(j.debug || {});
        setSavedCard(j.attendance_saved || []);
        var lc = document.getElementById("live-session-card");
        var lt = document.getElementById("live-session-title");
        if (lc) {
          var linked =
            j.session &&
            j.session.active &&
            j.session.class_id != null &&
            j.session.class_id !== undefined &&
            String(j.session.class_id).length > 0;
          lc.classList.toggle("card-session-live", !!(j.session && j.session.active && !linked));
        }
        if (lt) {
          var linked2 =
            j.session &&
            j.session.active &&
            j.session.class_id != null &&
            j.session.class_id !== undefined &&
            String(j.session.class_id).length > 0;
          if (j.session && j.session.active && !linked2) {
            lt.textContent = "";
            lt.appendChild(document.createTextNode("Live session "));
            var lp = document.createElement("span");
            lp.className = "class-live-pill";
            lp.textContent = "LIVE";
            lt.appendChild(lp);
          } else {
            lt.textContent = "Live session";
          }
        }
        renderUserClassCards(
          j.classes || [],
          !!(j.session && j.session.active),
          j.class || {},
          j.attendance_saved || [],
          j.session || {}
        );
      })
      .catch(function () {});
  }
  var ucWrap = document.getElementById("user-classes-cards");
  if (ucWrap) {
    ucWrap.addEventListener("click", function (ev) {
      var t = ev.target;
      if (!t || !t.classList) return;
      if (t.classList.contains("btn-start-class") && !t.classList.contains("disabled")) {
        var cid = t.getAttribute("data-class-id");
        if (cid) postAttendance("start", cid);
        return;
      }
      if (!t.classList.contains("btn-del-class")) return;
      var id = t.getAttribute("data-id");
      if (!id) return;
      fetch("/api/class", {
        method: "POST",
        headers: classApiHeaders(),
        body: JSON.stringify({ action: "delete", id: id }),
      })
        .then(function (r) {
          return r.json().then(function (j) {
            if (!r.ok) {
              if (j && j.error === "forbidden")
                window.alert("Not authorized to change class data.");
              return;
            }
            if (j && j.ok) tick();
          });
        });
    });
  }
  var btnAdd = document.getElementById("btn-add-class");
  if (btnAdd) {
    btnAdd.addEventListener("click", function () {
      var n = document.getElementById("new-class-name");
      var tm = document.getElementById("new-class-time");
      var tmEnd = document.getElementById("new-class-end-time");
      if (!n || !tm || !tmEnd) return;
      var name = (n.value || "").trim();
      var time = (tm.value || "").trim();
      var timeEnd = (tmEnd.value || "").trim();
      if (!name || !time || !timeEnd) {
        window.alert("Please enter class name, start time, and end time.");
        return;
      }
      if (time >= timeEnd) {
        window.alert("End time must be after start time.");
        return;
      }
      fetch("/api/class", {
        method: "POST",
        headers: classApiHeaders(),
        body: JSON.stringify({
          action: "create",
          name: name,
          start_time: time,
          end_time: timeEnd,
        }),
      })
        .then(function (r) {
          return r.json().then(function (j) {
            if (!r.ok) {
              if (j && j.error === "forbidden")
                window.alert("Not authorized to change class data.");
              return;
            }
            if (j && j.ok) {
              n.value = "";
              tm.value = "";
              tmEnd.value = "";
              tick();
            } else {
              var err = (j && j.error) || "Could not save class.";
              if (err === "end_must_be_after_start")
                err = "End time must be after start time.";
              if (err === "name_start_and_end_required")
                err = "Name, start, and end are required.";
              window.alert(err);
            }
          });
        })
        .catch(function () { window.alert("Could not save class."); });
    });
  }
  var btnClrAll = document.getElementById("btn-clear-all-classes");
  if (btnClrAll) {
    btnClrAll.addEventListener("click", function () {
      if (!window.confirm("Remove every saved class card? This cannot be undone.")) return;
      fetch("/api/class", {
        method: "POST",
        headers: classApiHeaders(),
        body: JSON.stringify({ action: "clear_all" }),
      })
        .then(function (r) {
          return r.json().then(function (j) {
            if (!r.ok) {
              if (j && j.error === "forbidden")
                window.alert("Not authorized to change class data.");
              return;
            }
            if (j && j.ok) tick();
            else window.alert((j && j.error) || "Could not clear.");
          });
        })
        .catch(function () { window.alert("Could not clear."); });
    });
  }
  var btnAttStart = document.getElementById("btn-att-start");
  var btnAttEnd = document.getElementById("btn-att-end");
  if (btnAttStart) btnAttStart.addEventListener("click", function () { postAttendance("start", ""); });
  if (btnAttEnd) btnAttEnd.addEventListener("click", function () { postAttendance("end", ""); });
  setInterval(tick, pollMs);
  tick();
})();