(function () {
  "use strict";

  var hostname = location.hostname.toLowerCase();
  var isLocalHost = /^(localhost|127\.0\.0\.1)$/.test(hostname);
  var isTunnel = /^[a-z0-9-]+\.(ngrok-free\.dev|ngrok-free\.app|ngrok\.io|trycloudflare\.com)$/i.test(hostname);
  var backendTunnel = "https://associated-preceding-networking-references.trycloudflare.com";

  var appConfig = window.APP_CONFIG || {};

  // When loaded on localhost or on the tunnel origin directly, use relative API calls.
  // When loaded on quizora.movb.workers.dev or any other host, route to the live tunnel.
  if (isLocalHost || isTunnel || location.origin === backendTunnel) {
    appConfig.apiBaseUrl = "";
  } else {
    appConfig.apiBaseUrl = backendTunnel;
  }

  appConfig.workerUrl = "https://quizora.movb.workers.dev";
  appConfig.backendMode = "local";
  window.APP_CONFIG = appConfig;
})();
