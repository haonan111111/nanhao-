/**
 * SetupWizard -- Stage 6 (sellable) first-run consent gate (P0-1, decision #3).
 *
 * A 3-step, forced gate shown before the main interface:
 *   1) what this is (boundary disclosure)
 *   2) agree to policy vX + confirm adulthood (NOT pre-checked)
 *   3) done
 *
 * On submit it writes `policy_agreement` + `adult_opt_in` to the consent ledger
 * (online: POST /consents; offline Local 演示: LocalStateStore.consents). A
 * policy-version upgrade invalidates the stored consent, forcing a re-run.
 *
 * Withdrawing `adult_opt_in` (ConsentController.withdrawAdultOptIn) re-invokes
 * SetupWizard.show() -- the user is treated as not-authorized.
 *
 * DOM-only module (no pure logic to unit-test). UMD: attaches `SetupWizard`.
 */
(function (global) {
  "use strict";

  // Known product policy (display fallback when the backend is unreachable).
  var FALLBACK_POLICY_VERSION = "1.0.0";
  var FALLBACK_EFFECTIVE_DATE = "2026-07-20";

  function SetupWizard(options) {
    options = options || {};
    this.consentController = options.consentController || null;
    this.localStore = options.localStore || null;
    this.getState = options.getState || null;
    this.currentStep = 1;
    this.totalSteps = 3;
    this.policyVersion = FALLBACK_POLICY_VERSION;
    this.effectiveDate = FALLBACK_EFFECTIVE_DATE;
    this.els = {};
  }

  SetupWizard.prototype._state = function () {
    if (this.getState) return this.getState();
    return typeof state !== "undefined" ? state : null;
  };

  SetupWizard.prototype._store = function () {
    return (
      this.localStore ||
      (typeof LocalStateStore !== "undefined" ? new LocalStateStore() : null)
    );
  };

  SetupWizard.prototype.init = function (els) {
    this.els = els || {};
    var self = this;
    if (this.els.back) this.els.back.addEventListener("click", function () { self.back(); });
    if (this.els.next) this.els.next.addEventListener("click", function () { self.next(); });
    if (this.els.submit) this.els.submit.addEventListener("click", function () { self.submit(); });
  };

  SetupWizard.prototype.show = function () {
    if (this.els.root) {
      this.els.root.hidden = false;
      this.els.root.classList.add("open");
    }
    this.goTo(1);
    // Focus management (T8): move focus into the dialog.
    if (this.els.root) this.els.root.focus();
  };

  SetupWizard.prototype.hide = function () {
    if (this.els.root) {
      this.els.root.hidden = true;
      this.els.root.classList.remove("open");
    }
  };

  SetupWizard.prototype.next = function () {
    if (this.currentStep < this.totalSteps) this.goTo(this.currentStep + 1);
  };

  SetupWizard.prototype.back = function () {
    if (this.currentStep > 1) this.goTo(this.currentStep - 1);
  };

  SetupWizard.prototype.goTo = function (step) {
    this.currentStep = step;
    this.renderStep();
  };

  SetupWizard.prototype.renderStep = function () {
    var stepEl = this.els.step;
    if (!stepEl) return;
    var html = "";
    if (this.currentStep === 1) {
      html =
        '<div class="wizard-step-body">' +
        "<p>这是<strong>原型</strong>：AI 由 mock 或你配置的供应商驱动，<strong>不收集病历，不替代专业医疗建议</strong>。</p>" +
        "<ul>" +
        "<li>数据默认最小化：完整历史需你主动开启。</li>" +
        "<li>设备当前多为模拟运行器（无真实硬件）。</li>" +
        "<li>离线演示模式下，删除 / 导出仅作用于本地浏览器存储。</li>" +
        "</ul>" +
        "</div>";
    } else if (this.currentStep === 2) {
      html =
        '<div class="wizard-step-body">' +
        '<label class="wizard-check"><input id="wizardPolicyAgree" type="checkbox" aria-label="同意产品政策 ' +
        escapeAttr(this.policyVersion) +
        '"> 我已阅读并同意《产品政策 v' +
        escapeHtml(this.policyVersion) +
        "》（生效 " +
        escapeHtml(this.effectiveDate) +
        "）</label>" +
        '<label class="wizard-check"><input id="wizardAdult" type="checkbox" aria-label="确认已成年"> 我确认我已成年（adult_opt_in）</label>' +
        '<p class="wizard-hint">两项均需勾选才能完成设置；我们不会默认替你勾选。</p>' +
        "</div>";
    } else {
      html =
        '<div class="wizard-step-body">' +
        "<p>✓ 你的同意已记录（policy_agreement / adult_opt_in）。</p>" +
        "<p>完成后即可进入主界面。你可随时在「设置」中查看或撤回同意。</p>" +
        "</div>";
    }
    stepEl.innerHTML = html;
    stepEl.setAttribute("aria-label", "设置向导 第 " + this.currentStep + " / " + this.totalSteps + " 步");

    // Toggle nav buttons per step.
    if (this.els.back) this.els.back.style.display = this.currentStep > 1 ? "" : "none";
    if (this.els.next) this.els.next.style.display = this.currentStep < this.totalSteps ? "" : "none";
    if (this.els.submit) this.els.submit.style.display = this.currentStep === this.totalSteps ? "" : "none";

    // Focus the first interactive control for keyboard users (T8).
    var firstInput = stepEl.querySelector("input, button");
    if (firstInput) firstInput.focus();
  };

  /**
   * Submit the wizard. Writes the two required consents bound to the policy
   * version. Returns true on success.
   */
  SetupWizard.prototype.submit = async function () {
    var policyAgreed = false;
    var adultAgreed = false;
    if (this.els.step) {
      var p = this.els.step.querySelector("#wizardPolicyAgree");
      var a = this.els.step.querySelector("#wizardAdult");
      policyAgreed = !!(p && p.checked);
      adultAgreed = !!(a && a.checked);
    }
    // Never silently proceed: both must be explicitly checked.
    if (!policyAgreed || !adultAgreed) {
      if (this.els.step) {
        var hint = this.els.step.querySelector(".wizard-hint");
        if (hint) hint.textContent = "请先勾选两项同意后再继续。";
      }
      return false;
    }

    var st = this._state();
    var online = st ? st.backendOnline : false;
    var evidence = {
      self_reported_adult: true,
      acknowledged_non_medical: true,
      policy_version: this.policyVersion,
    };

    try {
      if (online && this.consentController) {
        await this.consentController.grant(
          ["policy_agreement", "adult_opt_in"],
          this.policyVersion,
          evidence
        );
      } else {
        var store = this._store();
        if (store) {
          store.set("consents", {
            policy_version: this.policyVersion,
            scopes: {
              policy_agreement: { active: true, policy_version: this.policyVersion },
              adult_opt_in: { active: true, policy_version: this.policyVersion },
            },
          });
          store.set("policyVersion", this.policyVersion);
        }
      }
    } catch (_err) {
      if (this.els.step) {
        var h = this.els.step.querySelector(".wizard-hint");
        if (h) h.textContent = "提交失败：无法记录同意，请确认后端可达后重试。";
      }
      return false;
    }

    this.hide();
    return true;
  };

  // Load the policy version to display in the wizard (online or known fallback).
  SetupWizard.prototype.loadPolicy = async function () {
    var st = this._state();
    var online = st ? st.backendOnline : false;
    if (online && typeof apiFetch !== "undefined") {
      try {
        var policy = await apiFetch("/policy");
        if (policy && policy.policy_version) {
          this.policyVersion = policy.policy_version;
          this.effectiveDate = policy.effective_date || this.effectiveDate;
          return;
        }
      } catch (_err) {
        // fall through to known fallback
      }
    }
    this.policyVersion = FALLBACK_POLICY_VERSION;
    this.effectiveDate = FALLBACK_EFFECTIVE_DATE;
  };

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }
  function escapeAttr(value) {
    return escapeHtml(value);
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { SetupWizard: SetupWizard, FALLBACK_POLICY_VERSION: FALLBACK_POLICY_VERSION };
  } else {
    global.SetupWizard = SetupWizard;
  }
})(typeof window !== "undefined" ? window : globalThis);
