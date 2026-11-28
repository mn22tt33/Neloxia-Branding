(function () {
  "use strict";

  var hostname = location.hostname.toLowerCase();
  var isLocalHost = /^(localhost|127\.0\.0\.1)$/.test(hostname);
  var isTunnel = /^[a-z0-9-]+\.(ngrok-free\.dev|ngrok-free\.app|ngrok\.io|trycloudflare\.com)$/i.test(hostname);
  var backendTunnel = "https://api.quizora.online";

  var appConfig = window.APP_CONFIG || {};

  // When loaded on localhost, tunnel origin, or quizora.online directly, use relative API calls.
  // This completely eliminates cross-origin issues and keeps all cookies on the verified domain.
  if (isLocalHost || isTunnel || location.origin === backendTunnel || hostname === "quizora.online") {
    appConfig.apiBaseUrl = "";
  } else {
    appConfig.apiBaseUrl = backendTunnel;
  }

  appConfig.workerUrl = "https://quizora.online";
  appConfig.backendMode = "local";
  window.APP_CONFIG = appConfig;
})();
