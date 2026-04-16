/**
 * Minimal browser session for /api/v1 auth (sessionStorage).
 * Tokens are readable by scripts on this origin — use HTTPS in production.
 */
(function (global) {
  var K = {
    access: "gv_access_token",
    refresh: "gv_refresh_token",
    user: "gv_user_json",
  };

  function getAccessToken() {
    return sessionStorage.getItem(K.access);
  }

  function getRefreshToken() {
    return sessionStorage.getItem(K.refresh);
  }

  function getUser() {
    try {
      return JSON.parse(sessionStorage.getItem(K.user) || "{}");
    } catch (e) {
      return {};
    }
  }

  function clear() {
    sessionStorage.removeItem(K.access);
    sessionStorage.removeItem(K.refresh);
    sessionStorage.removeItem(K.user);
  }

  function saveFromLoginData(data) {
    if (!data || !data.access_token) return false;
    sessionStorage.setItem(K.access, data.access_token);
    sessionStorage.setItem(K.refresh, data.refresh_token || "");
    sessionStorage.setItem(K.user, JSON.stringify(data.user || {}));
    return true;
  }

  function redirectToLogin() {
    window.location.href = "/login";
  }

  function refreshAccessToken() {
    var rt = getRefreshToken();
    if (!rt) return Promise.resolve(false);
    return fetch("/api/v1/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: rt }),
    })
      .then(function (r) {
        return r.json().then(function (j) {
          if (!j || !j.ok || !j.data) return false;
          return saveFromLoginData(j.data);
        });
      })
      .catch(function () {
        return false;
      });
  }

  /** GET /api/v1/poll with Bearer; on 401 try one refresh then retry. */
  function ensureAuthenticated() {
    if (!getAccessToken()) {
      redirectToLogin();
      return Promise.resolve(false);
    }
    function pollOnce() {
      return fetch("/api/v1/poll", {
        method: "GET",
        headers: { Authorization: "Bearer " + getAccessToken() },
        cache: "no-store",
      });
    }
    return pollOnce()
      .then(function (r) {
        if (r.status === 401) {
          return refreshAccessToken().then(function (ok) {
            if (!ok) {
              clear();
              redirectToLogin();
              return false;
            }
            return pollOnce().then(function (r2) {
              if (!r2.ok) {
                clear();
                redirectToLogin();
                return false;
              }
              return true;
            });
          });
        }
        if (!r.ok) {
          clear();
          redirectToLogin();
          return false;
        }
        return true;
      })
      .catch(function () {
        clear();
        redirectToLogin();
        return false;
      });
  }

  function logout() {
    var rt = getRefreshToken();
    var p = Promise.resolve();
    if (rt) {
      p = fetch("/api/v1/auth/logout", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: rt }),
      }).catch(function () {});
    }
    return p.then(function () {
      clear();
      window.location.href = "/login";
    });
  }

  /**
   * fetch() with current access token. On HTTP 401, tries refresh once and retries the same request.
   * Returns the final Response (caller reads .json() etc.). On unrecoverable auth failure, clears session and redirects to /login.
   */
  function authorizedFetch(url, init) {
    init = init || {};
    function headersWithAuth() {
      var h = {};
      if (init.headers && typeof init.headers === "object") {
        Object.keys(init.headers).forEach(function (k) {
          h[k] = init.headers[k];
        });
      }
      var tok = getAccessToken();
      if (tok) h["Authorization"] = "Bearer " + tok;
      return h;
    }
    function doReq() {
      return fetch(url, Object.assign({}, init, { headers: headersWithAuth() }));
    }
    return doReq().then(function (r) {
      if (r.status !== 401) return r;
      return refreshAccessToken().then(function (ok) {
        if (!ok) {
          clear();
          redirectToLogin();
          return r;
        }
        return doReq().then(function (r2) {
          if (r2.status === 401) {
            clear();
            redirectToLogin();
          }
          return r2;
        });
      });
    });
  }

  /**
   * Small toast stack (expects #app-toast-host in the page; no-op if missing).
   */
  function showToast(message, opts) {
    if (!message) return;
    opts = opts || {};
    var dur = opts.duration != null ? opts.duration : 3400;
    var variant = opts.variant || "neutral";
    var host = document.getElementById("app-toast-host");
    if (!host) return;
    var el = document.createElement("div");
    el.className = "app-toast app-toast-" + variant;
    el.setAttribute("role", "status");
    el.textContent = message;
    host.appendChild(el);
    window.requestAnimationFrame(function () {
      el.classList.add("app-toast-in");
    });
    window.setTimeout(function () {
      el.classList.add("app-toast-out");
      window.setTimeout(function () {
        if (el.parentNode) el.parentNode.removeChild(el);
      }, 320);
    }, dur);
  }

  global.GVAuth = {
    keys: K,
    getAccessToken: getAccessToken,
    getRefreshToken: getRefreshToken,
    getUser: getUser,
    clear: clear,
    saveFromLoginData: saveFromLoginData,
    redirectToLogin: redirectToLogin,
    ensureAuthenticated: ensureAuthenticated,
    authorizedFetch: authorizedFetch,
    showToast: showToast,
    logout: logout,
  };
})(typeof window !== "undefined" ? window : this);
