/**
 * Change password panel on /app — uses GVAuth.authorizedFetch (Bearer).
 */
(function (global) {
  function text(id) {
    var el = document.getElementById(id);
    return el ? el.value || "" : "";
  }

  function setErr(msg) {
    var el = document.getElementById("cp-err");
    if (!el) return;
    el.textContent = msg || "";
    el.style.display = msg ? "block" : "none";
  }

  function init() {
    var form = document.getElementById("form-change-password");
    if (!form || typeof GVAuth === "undefined") return;

    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      setErr("");
      var cur = text("cp-current");
      var nw = text("cp-new");
      var c2 = text("cp-confirm");
      if (nw !== c2) {
        setErr("New password and confirmation do not match.");
        return;
      }
      var btn = document.getElementById("cp-submit");
      if (btn) btn.disabled = true;
      GVAuth.authorizedFetch("/api/v1/auth/change-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          current_password: cur,
          new_password: nw,
        }),
      })
        .then(function (r) {
          return r.json().then(function (j) {
            return { r: r, j: j };
          });
        })
        .then(function (o) {
          var j = o.j;
          if (j && j.ok && j.data && j.data.password_changed) {
            GVAuth.clear();
            window.location.href = "/login?pwchanged=1";
            return;
          }
          var code =
            j && j.error && j.error.code ? String(j.error.code) : "request_failed";
          setErr(code);
        })
        .catch(function () {
          setErr("network_error");
        })
        .then(function () {
          if (btn) btn.disabled = false;
        });
    });
  }

  global.GVAccountPassword = { init: init };
})(typeof window !== "undefined" ? window : this);
