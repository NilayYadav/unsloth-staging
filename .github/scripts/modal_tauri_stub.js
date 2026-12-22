(() => {
  const handlers = new Map();
  let nextId = 1;
  window.__unsloth_scene = { invokes: [], unstubbed: [], emit: null, hungCommands: [] };

  function emit(event, payload) {
    for (const [, h] of handlers) {
      if (h.event === event) h.cb({ event, id: 0, payload });
    }
  }
  window.__unsloth_scene.emit = emit;

  const answers = {
    // The live Studio this scene authenticated against: the page talks to the real backend
    // until the update starts, so the chat page hydrates from real data on both sides.
    // "owned_ready", not "attached_ready": an ATTACHED backend sets isExternalServer, and the
    // banner disables its install button for one, so the update could never be started.
    desktop_preflight: () => ({
      disposition: "owned_ready",
      port: __PORT__,
      can_auto_repair: false,
      reason: null,
    }),
    desktop_update_policy: () => ({
      mode: "in_app",
      releasePageBaseUrl: "https://github.com/unslothai/unsloth/releases/tag/",
      releaseTagPrefix: "v",
    }),
    desktop_update_cleanup_armed: () => true,
    check_desktop_update: () => ({
      currentVersion: "2026.9.1",
      version: "2099.1.0",
      date: "2026-09-17",
      body: "",
      rawJson: { pypi_version: "2099.1.0" },
    }),
    desktop_update_bundle_status: () => ({
      version: null,
      downloaded: false,
      downloading: false,
    }),
    // The backend is down because the updater stopped it. This is the answer that makes
    // the product build BACKEND_NOT_RUNNING_MESSAGE rather than "did not answer in time".
    check_backend_present: () => false,
    // The desktop auto-auth hands the webview the session this scene already created, so the
    // page is the owner on both sides rather than bouncing to /login.
    desktop_auth: () => ({ access_token: "__ACCESS__", refresh_token: "__REFRESH__" }),
    check_health: () => true,
    was_launched_hidden: () => false,
    confirm_backend_update: () => true,
    "plugin:window|is_maximized": () => false,
    "plugin:window|is_fullscreen": () => false,
    "plugin:window|is_focused": () => true,
    "plugin:window|is_resizable": () => true,
    "plugin:window|scale_factor": () => 1,
  };

  // Held open forever: the update sits in `updating-backend`, which is the phase that
  // stops the backend. Resolving it would move the screen on and close the window
  // this scene exists to photograph.
  const HUNG = { has: (c) => c === "start_backend_update" && window.__updateMode !== "fail" };

  window.__TAURI_INTERNALS__ = {
    metadata: { currentWindow: { label: "main" }, currentWebview: { windowLabel: "main", label: "main" } },
    transformCallback(cb) {
      const id = nextId++;
      window[`_${id}`] = cb;
      return id;
    },
    convertFileSrc(p) { return p; },
    invoke(cmd, args) {
      window.__unsloth_scene.invokes.push(cmd);
      if (cmd === "plugin:event|listen") {
        const id = nextId++;
        handlers.set(id, { event: args.event, cb: window[`_${args.handler}`] });
        return Promise.resolve(id);
      }
      if (cmd === "plugin:event|unlisten") {
        handlers.delete(args.eventId);
        return Promise.resolve(null);
      }
      if (HUNG.has(cmd)) {
        window.__unsloth_scene.hungCommands.push(cmd);
        return new Promise(() => {});
      }
      if (cmd === "start_backend_update") return Promise.reject("simulated update failure");
      if (cmd in answers) return Promise.resolve(answers[cmd]());
      // An object, never null: several callers do `'key' in result` on what they get back,
      // and a null default crashed the app into its error boundary instead of the chat page.
      window.__unsloth_scene.unstubbed.push(cmd);
      return Promise.resolve({});
    },
  };
})();
