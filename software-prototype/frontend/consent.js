/**
 * ConsentController -- Stage 6 (sellable) consent gating + linkage.
 *
 * Responsibilities:
 *  - Pure gate predicate `checkGate(consentsSummary, policyVersion)` -- directly
 *    unit-tested under Node with no DOM.
 *  - Browser orchestration against the existing backend ledger:
 *      * read `GET /consents` (summary) + `GET /policy` (current version);
 *      * `grant(scopes, policyVersion, evidence)` -> `POST /consents`;
 *      * `revoke(scope)` -> `POST /consents/revoke`;
 *      * `withdrawFullHistory()` / `withdrawAdultOptIn()` per decision #5.
 *
 * Honesty invariant: the frontend NEVER invents consent state. Every write goes
 * through the append-only `consent_ledger` via the backend; a policy-version
 * upgrade invalidates the gate so the wizard is forced to re-run.
 *
 * UMD: attaches to `window` in the browser; sets `module.exports` under Node so
 * the pure predicate is importable by `frontend/tests/ux-controls.test.mjs`.
 */
(function (global) {
  "use strict";

  /**
   * Pure gate predicate.
   *
   * @param {Object|null} consentsSummary  `GET /consents` body
   *        { policy_version, scopes: { policy_agreement: { active, policy_version } } }
   * @param {string} policyVersion  current product policy version (`GET /policy`)
   * @returns {boolean} true iff a *currently active* `policy_agreement` exists
   *          that is bound to the supplied (current) policy version.
   */
  function checkGate(consentsSummary, policyVersion) {
    if (!consentsSummary || typeof consentsSummary !== "object") return false;
    const scopes = consentsSummary.scopes;
    if (!scopes || typeof scopes !== "object") return false;
    const pa = scopes.policy_agreement;
    if (!pa || typeof pa !== "object") return false;
    // `active` already encodes the version match (the backend ledger's
    // has_active_consent checks the latest record's policy_version too), but we
    // re-assert the version here so the predicate is self-contained and robust
    // even if a future summary returns a record-bound version.
    return Boolean(pa.active) && pa.policy_version === policyVersion;
  }

  /**
   * Read-only consent scopes used by the wizard / settings views.
   * Mirrors backend `services/consent_ledger.ConsentScope` (no PII stored).
   */
  var CONSENT_SCOPES = {
    ADULT_OPT_IN: "adult_opt_in",
    FULL_HISTORY: "full_history",
    POLICY_AGREEMENT: "policy_agreement",
  };

  function ConsentController(options) {
    options = options || {};
    // `apiFetch` and `state` are globals provided by app.js (loaded after this
    // module). They are only referenced inside async methods, never at import.
    this.apiFetch = options.apiFetch || null;
    this.state = options.state || null;
  }

  ConsentController.prototype._fetch = function () {
    return this.apiFetch || (typeof apiFetch !== "undefined" ? apiFetch : null);
  };

  ConsentController.prototype._state = function () {
    return this.state || (typeof state !== "undefined" ? state : null);
  };

  /**
   * Async gate check: fetches the consent summary + current policy version and
   * delegates to the pure `checkGate`. Returns boolean.
   */
  ConsentController.prototype.fetchGate = async function () {
    const fetch = this._fetch();
    if (!fetch) return false;
    try {
      const [consents, policy] = await Promise.all([
        fetch("/consents"),
        fetch("/policy"),
      ]);
      const version = (policy && policy.policy_version) || "";
      return checkGate(consents, version);
    } catch (_err) {
      // Honest degradation: if we cannot read the gate, treat as ungated-fail
      // (show the wizard) rather than silently granting access.
      return false;
    }
  };

  /**
   * Grant one or more consent scopes, bound to the given policy version.
   * Calls `POST /consents` (the Stage 6 thin grant endpoint).
   */
  ConsentController.prototype.grant = async function (scopes, policyVersion, evidence) {
    const fetch = this._fetch();
    if (!fetch) throw new Error("apiFetch unavailable");
    const scopeList = Array.isArray(scopes) ? scopes : [scopes];
    const body = {
      scopes: scopeList,
      policy_version: policyVersion,
    };
    if (evidence && typeof evidence === "object") {
      body.evidence = evidence;
    }
    return fetch("/consents", {
      method: "POST",
      body: JSON.stringify(body),
    });
  };

  /**
   * Append a `revoked` record for a scope (append-only; never edits history).
   */
  ConsentController.prototype.revoke = async function (scope) {
    const fetch = this._fetch();
    if (!fetch) throw new Error("apiFetch unavailable");
    return fetch("/consents/revoke", {
      method: "POST",
      body: JSON.stringify({ scope: scope }),
    });
  };

  /**
   * Withdraw full-history consent (decision #5):
   *   1) turn memory off: POST /memory/full-history { enabled: false }
   *   2) append a revoked record for `full_history`
   * The consent ledger is append-only -- we never edit the prior grant.
   */
  ConsentController.prototype.withdrawFullHistory = async function () {
    const fetch = this._fetch();
    if (!fetch) throw new Error("apiFetch unavailable");
    await fetch("/memory/full-history", {
      method: "POST",
      body: JSON.stringify({ enabled: false }),
    });
    await this.revoke(CONSENT_SCOPES.FULL_HISTORY);
    const st = this._state();
    if (st) st.fullMemory = false;
  };

  /**
   * Withdraw adult opt-in (decision #5): append a revoked record, then the
   * caller re-shows the wizard (treated as not-authorized).
   */
  ConsentController.prototype.withdrawAdultOptIn = async function () {
    await this.revoke(CONSENT_SCOPES.ADULT_OPT_IN);
  };

  var api = {
    ConsentController: ConsentController,
    checkGate: checkGate,
    CONSENT_SCOPES: CONSENT_SCOPES,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.ConsentController = ConsentController;
    global.checkGate = checkGate;
    global.CONSENT_SCOPES = CONSENT_SCOPES;
  }
})(typeof window !== "undefined" ? window : globalThis);
