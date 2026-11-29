(function () {
  "use strict";

  var hostname = location.hostname.toLowerCase();
  var isLocalHost = /^(localhost|127\.0\.0\.1)$/.test(hostname);
  var isTunnel = /^[a-z0-9-]+\.(ngrok-free\.dev|ngrok-free\.app|ngrok\.io|trycloudflare\.com)$/i.test(hostname);
  var isOfficialSite = hostname === "quizora.online" || hostname === "www.quizora.online";
  var backendTunnel = "https://api.quizora.online";

  var appConfig = window.APP_CONFIG || {};

  // Use same-origin API routes on the official site; the Worker forwards them to the live tunnel.
  if (isLocalHost || isTunnel || isOfficialSite || location.origin === backendTunnel) {
    appConfig.apiBaseUrl = "";
  } else {
    appConfig.apiBaseUrl = backendTunnel;
  }

  appConfig.workerUrl = "https://quizora.online";
  appConfig.backendMode = "local";
  window.APP_CONFIG = appConfig;
})();
