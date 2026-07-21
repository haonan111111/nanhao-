/**
 * Asset manifest for the avatar content pipeline (Stage 5, sellable).
 *
 * This is a lightweight placeholder slot list. The real 3D hologram renderer
 * is DEFERRED (Decision Rule) -- these entries are honest placeholders only.
 * Real 3D assets are meant to replace this manifest + the render layer WITHOUT
 * touching the AvatarStateMachine (the state vocabulary stays the single
 * source of truth). P1-3: multiple placeholder skins prove the manifest can
 * swap visuals without changing the state machine.
 */
(function (global) {
  "use strict";

  var STATE_VARIANTS = {
    idle: { pose: "breathe" },
    listening: { pose: "pulse-ring" },
    thinking: { pose: "think-pulse" },
    speaking: { pose: "lip-sync" },
    waking: { pose: "rise" },
    homecoming: { pose: "rise+wave" },
    sleeping: { pose: "sleeping" },
    error: { pose: "glitch" },
    blocked: { pose: "shield-pulse" },
  };

  var ASSET_MANIFEST = {
    schema_version: "avatar.asset.manifest.v1",
    render_mode: "placeholder(deferred)",
    note: "Real 3D hologram rendering is deferred (Decision Rule). " +
      "These are placeholder slots only; swap this manifest + render layer " +
      "to attach a real renderer without changing the state machine.",
    // P1-3: two placeholder skins to prove skinnability.
    skins: [
      {
        id: "cyan-companion",
        type: "placeholder",
        placeholder: true,
        label: "青色陪伴体（默认占位）",
        glow: "#40d9ff",
        accent: "#b693ff",
        stateVariants: STATE_VARIANTS,
      },
      {
        id: "amber-companion",
        type: "placeholder",
        placeholder: true,
        label: "琥珀陪伴体（可换肤占位）",
        glow: "#ffd166",
        accent: "#ff6b6b",
        stateVariants: STATE_VARIANTS,
      },
    ],
  };

  // Resolve the placeholder asset descriptor for a given avatar state. The
  // default skin is used; a real renderer would pick a skin by id.
  function resolveForState(state) {
    var skin = ASSET_MANIFEST.skins[0];
    var variant = skin.stateVariants[state] || { pose: "idle" };
    return {
      skin_id: skin.id,
      type: skin.type,
      placeholder: skin.placeholder,
      glow: skin.glow,
      accent: skin.accent,
      pose: variant.pose,
    };
  }

  function resolveForSkin(skinId, state) {
    var skin = null;
    for (var i = 0; i < ASSET_MANIFEST.skins.length; i++) {
      if (ASSET_MANIFEST.skins[i].id === skinId) {
        skin = ASSET_MANIFEST.skins[i];
        break;
      }
    }
    if (!skin) {
      skin = ASSET_MANIFEST.skins[0];
    }
    var variant = skin.stateVariants[state] || { pose: "idle" };
    return {
      skin_id: skin.id,
      type: skin.type,
      placeholder: skin.placeholder,
      glow: skin.glow,
      accent: skin.accent,
      pose: variant.pose,
    };
  }

  var api = {
    ASSET_MANIFEST: ASSET_MANIFEST,
    resolveForState: resolveForState,
    resolveForSkin: resolveForSkin,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.ASSET_MANIFEST = ASSET_MANIFEST;
    global.resolveAvatarAsset = resolveForState;
    global.resolveAvatarAssetForSkin = resolveForSkin;
  }
})(typeof window !== "undefined" ? window : globalThis);
