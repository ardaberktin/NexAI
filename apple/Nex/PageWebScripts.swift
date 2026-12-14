/// Two worlds share DOM events containing bounded strings. Only the isolated world
/// has a WebKit message handler, and only the sandboxed child receives the snapshot.
enum PageWebScripts {
    static let bootstrap = #"""
    (() => {
      if (self === top || parent !== top || location.href !== "about:srcdoc") return;

      // Block browser features outside the fetch directives of CSP.
      for (const name of ["RTCPeerConnection", "webkitRTCPeerConnection", "WebTransport",
                          "Notification", "PaymentRequest", "ApplePaySession", "open", "showOpenFilePicker",
                          "SpeechRecognition", "webkitSpeechRecognition", "DeviceMotionEvent", "DeviceOrientationEvent"]) {
        Object.defineProperty(window, name, {value: undefined, configurable: false, writable: false});
      }
      for (const name of ["mediaDevices", "credentials", "geolocation", "clipboard", "share"]) {
        Object.defineProperty(navigator, name, {value: undefined, configurable: false, writable: false});
      }
      if (HTMLInputElement.prototype.showPicker) {
        const picker = HTMLInputElement.prototype.showPicker;
        Object.defineProperty(HTMLInputElement.prototype, "showPicker", {
          value() { if (this.type !== "file") return picker.call(this); },
          writable: false, configurable: false
        });
      }

      const send = detail => document.dispatchEvent(new CustomEvent("nex-request", {detail: JSON.stringify(detail)}));
      const report = message => send({kind: "diagnostic", text: String(message).slice(0, 460)});
      addEventListener("error", e => report((e.lineno ? "Line " + e.lineno + ": " : "") + e.message));
      addEventListener("unhandledrejection", e => report(e.reason?.message ?? e.reason));
      addEventListener("securitypolicyviolation", e => report("Blocked by offline policy: " + e.violatedDirective));

      document.addEventListener("nex-boot", event => {
        event.preventDefault();
        const app = JSON.parse(event.detail);
        let data = JSON.parse(app.data), state = JSON.parse(app.state);
        const listeners = new Set();
        let number = 0;
        const pending = new Map();
        document.addEventListener("nex-response", event => {
          const result = JSON.parse(event.detail);
          const promise = pending.get(result.number);
          if (!promise) return;
          pending.delete(result.number);
          if (result.error) promise.reject(new Error(result.error));
          else promise.resolve(result.json);
        });
        function request(kind, value, id) {
          return new Promise((resolve, reject) => {
            if (pending.size >= 4) throw new Error("Wait for previous requests to finish.");
            const json = JSON.stringify(value);
            if (!json || json.length > 262144) throw new Error("Invalid or oversized request.");
            number++;
            pending.set(number, {resolve, reject});
            send({kind, id, json, number});
          });
        }

        const api = Object.freeze({
          version: 1,
          get data() { return data; },
          get state() { return state; },
          onData(callback) {
            if (typeof callback !== "function") throw new TypeError("Provide a data callback.");
            listeners.add(callback);
            return () => listeners.delete(callback);
          },
          async saveState(value) {
            if (app.preview) {
              const json = JSON.stringify(value);
              if (!json || new TextEncoder().encode(json).length > 262144) throw new Error("Invalid state.");
              state = JSON.parse(json);
            } else {
              state = JSON.parse(await request("save", value));
            }
          },
          async requestAction(id, input = {}) {
            if (app.preview) throw new Error("Actions are disabled in Preview.");
            if (typeof id !== "string" || id.length > 40) throw new Error("Invalid action.");
            return JSON.parse(await request("action", input, id));
          }
        });
        Object.defineProperty(window, "nex", {value: api});
        document.addEventListener("nex-update", event => {
          const update = JSON.parse(event.detail);
          if (update.data !== undefined) data = JSON.parse(update.data);
          if (update.state !== undefined) state = JSON.parse(update.state);
          for (const fn of listeners) {
            try { fn(data, state); } catch (error) { report(error); }
          }
        });
        const style = document.createElement("style");
        style.textContent = app.css;
        document.head.append(style);
        document.body.innerHTML = app.html;
        const program = document.createElement("script");
        program.textContent = app.javascript;
        document.body.append(program);
      }, {once: true});
    })();
    """#

    static let bridge = #"""
    (() => {
      if (self === top || parent !== top || location.href !== "about:srcdoc") return;
      const post = value => window.webkit.messageHandlers.nexPage.postMessage(value);
      const emit = (kind, value) => document.dispatchEvent(new CustomEvent(kind, {
        detail: JSON.stringify(value), cancelable: true
      }));
      let gesture = null;
      window.addEventListener("click", click => {
        if (click.target instanceof HTMLInputElement && click.target.type === "file") {
          click.preventDefault();
          return;
        }
        if (click.isTrusted) gesture = click;
      }, true);
      for (const event of ["drop", "dragover", "dragstart", "contextmenu", "paste"]) {
        window.addEventListener(event, e => {
          if (event === "paste" && !e.clipboardData?.files.length) return;
          e.preventDefault();
          e.stopImmediatePropagation();
        }, true);
      }

      let lastError = -Infinity;
      let lastRequest = -Infinity;
      document.addEventListener("nex-request", async event => {
        if (typeof event.detail !== "string" || event.detail.length > 536000) return;
        let payload;
        try { payload = JSON.parse(event.detail); } catch { return; }
        if (!payload || typeof payload !== "object") return;
        const {kind, id, json, number, text} = payload;
        if (kind === "diagnostic" && typeof text === "string") {
          if (performance.now() - lastError > 500) {
            lastError = performance.now();
            post({kind, text: text.slice(0, 460)}).catch(() => {});
          }
          return;
        }
        if (!Number.isSafeInteger(number)) return;
        try {
          if (typeof json !== "string" || json.length > 262144) throw new Error("Invalid page request.");
          if (performance.now() - lastRequest < 100) throw new Error("Too many page requests.");
          let response;
          if (kind === "action") {
            if (!gesture || gesture.eventPhase === Event.NONE) throw new Error("Tap a page control first.");
            gesture = null;
            if (typeof id !== "string" || id.length > 40 || json.length > 16384) throw new Error("Invalid action.");
            lastRequest = performance.now();
            response = await post({kind, id, json});
          } else if (kind === "save") {
            lastRequest = performance.now();
            response = await post({kind, json});
          } else return;
          emit("nex-response", {number, json: response});
        } catch (error) {
          emit("nex-response", {number, error: String(error)});
        }
      });
      post({kind: "boot"}).then(app => {
        if (!emit("nex-boot", app)) return post({kind: "ready"});
      }).catch(() => {});
    })();
    """#

    static let update = #"""
    document.dispatchEvent(new CustomEvent("nex-update", {detail: JSON.stringify(update)}));
    """#
}
