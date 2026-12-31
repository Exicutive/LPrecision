import assert from "node:assert/strict";
import test from "node:test";
import { fetchJsonWithTimeout, fetchWithTimeout } from "../js/api-request.js";

globalThis.window = {
  location: { pathname: "/workspace/", search: "" },
};

const { state } = await import("../js/data.js?v=20261230-auth-session-hardening");
const { signOutConfirmationModal } = await import(
  "../js/views/modals.js?v=20261230-auth-session-hardening"
);

test("a stalled API request times out with a recoverable error", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (_url, { signal }) => new Promise((_resolve, reject) => {
    signal.addEventListener("abort", () => {
      reject(new DOMException("Request aborted", "AbortError"));
    }, { once: true });
  });

  try {
    await assert.rejects(
      fetchWithTimeout("/api/accounts/me/", {}, 5),
      (error) => error.code === "REQUEST_TIMEOUT" && /did not respond in time/.test(error.message),
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("a response whose JSON body stalls also times out", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (_url, { signal }) => Promise.resolve({
    headers: new Headers({ "content-type": "application/json" }),
    json: () => new Promise((_resolve, reject) => {
      signal.addEventListener("abort", () => {
        reject(new DOMException("Request aborted", "AbortError"));
      }, { once: true });
    }),
  });

  try {
    await assert.rejects(
      fetchJsonWithTimeout("/api/accounts/me/", {}, 5),
      (error) => error.code === "REQUEST_TIMEOUT",
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("sign-out dialog gives the required confirmation and accessible labels", () => {
  state.signOutInProgress = false;
  state.signOutError = "";
  const html = signOutConfirmationModal();

  assert.match(html, /role="alertdialog"/);
  assert.match(html, /aria-modal="true"/);
  assert.match(html, /Are you sure you want to sign out\?/);
  assert.match(
    html,
    /You will be signed out of your TerraLedger account and will need to sign in again to access your properties and dashboard\./,
  );
  assert.match(html, />Cancel<\/button>/);
  assert.match(html, />Yes, Sign Out<\/button>/);
});

test("sign-out dialog disables both actions while logout is processing", () => {
  state.signOutInProgress = true;
  const html = signOutConfirmationModal();

  assert.match(html, /id="sign-out-cancel"[^>]*disabled/);
  assert.match(html, /data-action="confirm-sign-out"[^>]*disabled/);
  assert.match(html, /Signing out…/);
});

test("sign-out dialog escapes logout errors before rendering them", () => {
  state.signOutInProgress = false;
  state.signOutError = "Could not sign out <script>alert(1)</script>";
  const html = signOutConfirmationModal();

  assert.match(html, /Could not sign out &lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.doesNotMatch(html, /<script>alert\(1\)<\/script>/);
  state.signOutError = "";
});
