/**
 * Admin user management for /app (plain DOM; requires GVAuth + admin role).
 */
(function (global) {
  var ROLES = ["viewer", "instructor", "admin"];

  function byId(id) {
    return document.getElementById(id);
  }

  function toast(msg, variant) {
    if (GVAuth.showToast) GVAuth.showToast(msg, { variant: variant || "neutral" });
  }

  function clearBanners() {
    var e = byId("admin-err");
    var o = byId("admin-ok");
    if (e) {
      e.textContent = "";
      e.classList.remove("visible");
    }
    if (o) {
      o.textContent = "";
      o.classList.remove("visible");
    }
  }

  function clearCreateUserFieldErr() {
    var e = byId("create-user-field-err");
    if (e) {
      e.textContent = "";
      e.classList.remove("visible");
    }
    ["new-email", "new-password"].forEach(function (id) {
      var inp = byId(id);
      if (inp) inp.classList.remove("input-invalid");
    });
  }

  function showCreateUserFieldErr(msg, focusId) {
    clearCreateUserFieldErr();
    var e = byId("create-user-field-err");
    if (e) {
      e.textContent = msg;
      e.classList.add("visible");
    }
    if (focusId) {
      var inp = byId(focusId);
      if (inp) inp.classList.add("input-invalid");
    }
  }

  function showError(msg) {
    clearBanners();
    clearCreateUserFieldErr();
    var e = byId("admin-err");
    if (e) {
      e.textContent = msg || "Something went wrong.";
      e.classList.add("visible");
    }
  }

  function showSuccess(msg) {
    var e = byId("admin-err");
    if (e) {
      e.textContent = "";
      e.classList.remove("visible");
    }
    var o = byId("admin-ok");
    if (o) {
      o.textContent = msg || "Done.";
      o.classList.add("visible");
    }
    window.setTimeout(function () {
      if (o && o.textContent === msg) {
        o.textContent = "";
        o.classList.remove("visible");
      }
    }, 5000);
  }

  function errMsgFromV1(j) {
    if (!j || !j.error) return "Request failed.";
    var c = j.error.code || "";
    var m = j.error.message;
    if (c === "email_already_exists") return "That email is already registered.";
    if (c === "cannot_disable_self") return "You cannot disable your own account.";
    if (c === "user_not_found") return "User not found.";
    if (c === "invalid_role") return "Invalid role.";
    if (c === "email_and_password_required") return "Email and password are required.";
    if (c === "invalid_request" && m) return m;
    if (c) return c.replace(/_/g, " ");
    return "Request failed.";
  }

  function currentUserId() {
    var u = GVAuth.getUser();
    return u && u.id != null ? Number(u.id) : null;
  }

  function roleOptionsHtml(selected) {
    var s = (selected || "").toLowerCase();
    return ROLES.map(function (r) {
      return (
        '<option value="' +
        r +
        '"' +
        (r === s ? " selected" : "") +
        ">" +
        r +
        "</option>"
      );
    }).join("");
  }

  function rowEmail(tr) {
    if (!tr || !tr.cells || !tr.cells[0]) return "this user";
    return tr.cells[0].textContent.trim() || "this user";
  }

  function renderUsers(users) {
    var tbody = byId("users-tbody");
    if (!tbody) return;
    if (!users || !users.length) {
      tbody.innerHTML =
        '<tr><td colspan="4" class="empty-cell">No user accounts in the auth database yet. Create one above.</td></tr>';
      return;
    }
    var myId = currentUserId();
    tbody.innerHTML = users
      .map(function (u) {
        var id = Number(u.id);
        var active = u.is_active;
        var isSelf = myId != null && id === myId;
        var statusLabel = active ? "Active" : "Disabled";
        var statusClass = active ? "status-on" : "status-off";
        var roleLower = String(u.role || "").toLowerCase();
        var disableBtn =
          '<button type="button" class="btn-sm btn-warn" data-act="disable" data-id="' +
          id +
          '"' +
          (isSelf ? " disabled title=\"You can't disable your own account\"" : "") +
          ">Disable</button>";
        var enableBtn =
          '<button type="button" class="btn-sm" data-act="enable" data-id="' +
          id +
          '"' +
          (active ? " disabled" : "") +
          ">Enable</button>";
        return (
          "<tr data-user-id=\"" +
          id +
          "\">" +
          "<td>" +
          escapeHtml(u.email || "") +
          "</td>" +
          '<td><span class="badge-role">' +
          escapeHtml(String(u.role || "")) +
          "</span></td>" +
          '<td><span class="' +
          statusClass +
          '">' +
          statusLabel +
          "</span></td>" +
          "<td class=\"td-actions\">" +
          '<select class="role-sel" data-id="' +
          id +
          '" data-current-role="' +
          escapeHtml(roleLower) +
          '" aria-label="Change role">' +
          roleOptionsHtml(u.role) +
          "</select> " +
          enableBtn +
          " " +
          disableBtn +
          "</td>" +
          "</tr>"
        );
      })
      .join("");
  }

  function escapeHtml(s) {
    var d = document.createElement("div");
    d.textContent = s;
    return d.innerHTML;
  }

  function setLoading(on) {
    var st = byId("users-status");
    if (st) st.textContent = on ? "Loading users…" : "";
    var tbl = byId("users-table-wrap");
    if (tbl) tbl.classList.toggle("loading", !!on);
  }

  function loadUsers() {
    clearBanners();
    setLoading(true);
    return GVAuth.authorizedFetch("/api/v1/admin/users", { method: "GET", cache: "no-store" })
      .then(function (r) {
        return r.json().then(function (j) {
          return { r: r, j: j };
        });
      })
      .then(function (o) {
        setLoading(false);
        if (!o.j.ok) {
          showError(errMsgFromV1(o.j));
          renderUsers([]);
          return;
        }
        renderUsers((o.j.data && o.j.data.users) || []);
      })
      .catch(function () {
        setLoading(false);
        showError("Network error.");
        renderUsers([]);
      });
  }

  function postJson(path, body) {
    return GVAuth.authorizedFetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    }).then(function (r) {
      return r.json().then(function (j) {
        return { r: r, j: j };
      });
    });
  }

  function wireCreateForm() {
    var form = byId("form-create-user");
    if (!form) return;
    ["new-email", "new-password"].forEach(function (id) {
      var inp = byId(id);
      if (inp) {
        inp.addEventListener("input", clearCreateUserFieldErr);
        inp.addEventListener("change", clearCreateUserFieldErr);
      }
    });
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      clearBanners();
      clearCreateUserFieldErr();
      var email = (byId("new-email").value || "").trim();
      var password = byId("new-password").value || "";
      var role = (byId("new-role").value || "instructor").toLowerCase();
      if (!email) {
        showCreateUserFieldErr("Enter an email address.", "new-email");
        return;
      }
      if (!password) {
        showCreateUserFieldErr("Enter a password.", "new-password");
        return;
      }
      if (password.length < 8) {
        showCreateUserFieldErr("Use at least 8 characters for the password.", "new-password");
        return;
      }
      var btn = byId("btn-create-user");
      if (btn) btn.disabled = true;
      postJson("/api/v1/admin/users", { email: email, password: password, role: role })
        .then(function (o) {
          if (!o.j.ok) {
            showError(errMsgFromV1(o.j));
            return;
          }
          showSuccess("User created.");
          toast("User created.", "ok");
          byId("new-email").value = "";
          byId("new-password").value = "";
          return loadUsers();
        })
        .catch(function () {
          showError("Network error.");
        })
        .then(function () {
          if (btn) btn.disabled = false;
        });
    });
  }

  function wireTableDelegation() {
    var wrap = byId("users-table-wrap");
    if (!wrap) return;
    wrap.addEventListener("click", function (ev) {
      var t = ev.target;
      if (!t || !t.getAttribute) return;
      var act = t.getAttribute("data-act");
      var id = t.getAttribute("data-id");
      if (!act || !id) return;
      ev.preventDefault();
      var row = t.closest("tr");
      var email = rowEmail(row);
      if (act === "disable") {
        if (
          !window.confirm(
            "Disable user \"" +
              email +
              "\"?\n\nThey will be signed out everywhere and cannot log in until an admin enables them again."
          )
        ) {
          return;
        }
      } else if (act === "enable") {
        if (!window.confirm("Enable \"" + email + "\" so they can sign in again?")) {
          return;
        }
      }
      clearBanners();
      var path = "/api/v1/admin/users/" + id + "/" + act;
      postJson(path, {})
        .then(function (o) {
          if (!o.j.ok) {
            showError(errMsgFromV1(o.j));
            return;
          }
          if (act === "disable") {
            showSuccess("User disabled.");
            toast("User disabled.", "neutral");
          } else {
            showSuccess("User enabled.");
            toast("User enabled.", "neutral");
          }
          return loadUsers();
        })
        .catch(function () {
          showError("Network error.");
        });
    });
    wrap.addEventListener("change", function (ev) {
      var t = ev.target;
      if (!t || !t.classList || !t.classList.contains("role-sel")) return;
      var id = t.getAttribute("data-id");
      var role = (t.value || "").toLowerCase();
      var prev = (t.getAttribute("data-current-role") || "").toLowerCase();
      if (!id) return;
      if (role === prev) return;
      var row = t.closest("tr");
      var email = rowEmail(row);
      if (
        !window.confirm(
          "Change role for \"" +
            email +
            '" from "' +
            prev +
            '" to "' +
            role +
            '"?\n\nPermissions change immediately.'
        )
      ) {
        t.value = prev;
        return;
      }
      clearBanners();
      postJson("/api/v1/admin/users/" + id + "/role", { role: role })
        .then(function (o) {
          if (!o.j.ok) {
            showError(errMsgFromV1(o.j));
            t.value = prev;
            return loadUsers();
          }
          if (Number(id) === currentUserId() && role !== "admin") {
            window.location.reload();
            return;
          }
          showSuccess("Role updated.");
          toast("Role updated.", "ok");
          return loadUsers();
        })
        .catch(function () {
          showError("Network error.");
          t.value = prev;
        });
    });
  }

  function fmtDetails(d) {
    if (!d || typeof d !== "object") return "—";
    try {
      return JSON.stringify(d);
    } catch (e) {
      return "—";
    }
  }

  function renderAuditEvents(events) {
    var tbody = byId("audit-tbody");
    if (!tbody) return;
    if (!events || !events.length) {
      tbody.innerHTML =
        '<tr><td colspan="5" class="empty-cell">No audit entries yet.</td></tr>';
      return;
    }
    tbody.innerHTML = events
      .map(function (e) {
        var actor =
          (e.actor_email ? esc(String(e.actor_email)) : "—") +
          (e.actor_user_id != null ? " <small>(#" + esc(String(e.actor_user_id)) + ")</small>" : "");
        var tgt =
          (e.target_type ? esc(String(e.target_type)) : "—") +
          (e.target_id ? " / " + esc(String(e.target_id)) : "");
        return (
          "<tr>" +
          "<td>" +
          esc(String(e.created_at || "")) +
          "</td>" +
          "<td>" +
          actor +
          "</td>" +
          "<td>" +
          esc(String(e.action || "")) +
          "</td>" +
          "<td>" +
          tgt +
          "</td>" +
          "<td style=\"font-size:0.75rem;word-break:break-all\">" +
          esc(fmtDetails(e.details)) +
          "</td>" +
          "</tr>"
        );
      })
      .join("");
  }

  function loadAudit() {
    var st = byId("audit-status");
    var wrap = byId("audit-table-wrap");
    if (st) st.textContent = "Loading…";
    if (wrap) wrap.classList.add("loading");
    return GVAuth.authorizedFetch("/api/v1/admin/audit?limit=100", { method: "GET", cache: "no-store" })
      .then(function (r) {
        return r.json().then(function (j) {
          return { r: r, j: j };
        });
      })
      .then(function (o) {
        if (wrap) wrap.classList.remove("loading");
        if (st) st.textContent = "";
        if (!o.j.ok) {
          showError(errMsgFromV1(o.j));
          renderAuditEvents([]);
          return;
        }
        renderAuditEvents((o.j.data && o.j.data.events) || []);
        if (st) st.textContent = "Showing up to 100 newest entries.";
      })
      .catch(function () {
        if (wrap) wrap.classList.remove("loading");
        if (st) st.textContent = "";
        showError("Network error loading audit log.");
        renderAuditEvents([]);
      });
  }

  function wireAudit() {
    var b = byId("btn-audit-refresh");
    if (b) b.addEventListener("click", function () { loadAudit(); });
  }

  function init() {
    wireCreateForm();
    wireTableDelegation();
    wireAudit();
    return loadUsers();
  }

  global.GVAppAdmin = { init: init, loadUsers: loadUsers, loadAudit: loadAudit };
})(typeof window !== "undefined" ? window : this);
