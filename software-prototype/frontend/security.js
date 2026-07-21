/**
 * SecurityController -- Stage7 (sellable) orchestration of `/security/*`
 * and the local `FrontendCrypto` (P0-2 / P0-3 / P0-4 / P0-5 / P1-1).
 *
 * Methods (all async, all go through the shared `apiFetch` so HTTP
 * errors are surfaced honestly by the caller, e.g. app.js):
 *   status()         -> GET  /security/status   (readable while locked)
 *   unlock(pw)      -> POST /security/unlock
 *   setPassphrase(pw, old) -> POST /security/passphrase
 *   rotateKey()      -> POST /security/rotate-key
 *   erase()          -> POST /security/erase   (crypto-erasure)
 *   verifyExport(e)  -> POST /security/verify-export
 *
 * This module does NOT render any DOM and does NOT decide what an
 * error means -- that honest mapping (423 -> unlock modal, 500 ->
 * "data unavailable") lives in app.js / SettingsView. (Lead decision #1:
 * no silent degradation.)
 *
 * UMD: attaches `SecurityController` to `window`; sets `module.exports`
 * under Node so it can be unit-tested.
 */
(function (global) {
  "use strict";

  function SecurityController(options) {
    options = options || {};
    this.apiFetch = options.apiFetch || null;
    this.getState = options.getState || null;
  }

  SecurityController.prototype._fetch = function () {
    return (
      this.apiFetch ||
      (typeof apiFetch !== "undefined" ? apiFetch : null)
    );
  };

  SecurityController.prototype._post = async function (path, bodyObj) {
    var fetch = this._fetch();
    if (!fetch) throw new Error("no_api");
    return fetch(path, {
      method: "POST",
      body: JSON.stringify(bodyObj || {}),
    });
  };

  /** GET /security/status -- readable even while the key is locked. */
  SecurityController.prototype.status = async function () {
    var fetch = this._fetch();
    if (!fetch) throw new Error("no_api");
    return fetch("/security/status");
  };

  /** POST /security/unlock {passphrase}. Resolves on 200; `apiFetch`
   * throws on 401 (wrong passphrase) / 423 (locked) for the caller. */
  SecurityController.prototype.unlock = async function (passphrase) {
    return this._post("/security/unlock", { passphrase: passphrase || "" });
  };

  /** POST /security/passphrase {passphrase, old_passphrase?}. */
  SecurityController.prototype.setPassphrase = async function (passphrase, old) {
    return this._post("/security/passphrase", {
      passphrase: passphrase || "",
      old_passphrase: old || null,
    });
  };

  /** POST /security/rotate-key -- re-encrypt every file under a new MK. */
  SecurityController.prototype.rotateKey = async function () {
    return this._post("/security/rotate-key", {});
  };

  /** POST /security/erase -- crypto-erasure (P0-4). */
  SecurityController.prototype.erase = async function () {
    return this._post("/security/erase", {});
  };

  /** POST /security/verify-export {export} -> {valid, reason?}. */
  SecurityController.prototype.verifyExport = async function (exportObj) {
    return this._post("/security/verify-export", { export: exportObj });
  };

  var api = { SecurityController: SecurityController };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.SecurityController = SecurityController;
  }
})(typeof window !== "undefined" ? window : globalThis);
