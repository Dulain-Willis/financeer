// Plaid Link in the browser: the Connect and Reconnect buttons.
//
// A button with data-plaid-link="new" starts a brand-new connection;
// data-plaid-link="update" reconnects the existing one (Plaid's update mode,
// which uses no new slot). The flow:
//   1. ask the app for a link token (POST /connect/link-token),
//   2. Plaid Link opens; the owner signs in to the bank,
//   3. new: send Link's public token to the app (POST /connect/exchange);
//      update: tell the app the login works again (POST /connect/reconnected).
// Banks that sign in with OAuth may send the browser to /oauth-return, which
// picks the flow up again from what step 1 saved in localStorage.

const LINK_STORAGE_KEY = "financeerPlaidLink";

function showConnectError(message) {
  document.querySelectorAll("[data-connect-error]").forEach((el) => { el.textContent = message; });
}

async function postJson(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Something went wrong. Try again.");
  return data;
}

function openLink(linkToken, mode, receivedRedirectUri) {
  const options = {
    token: linkToken,
    onSuccess: (publicToken) => finishLink(mode, publicToken),
    onExit: (error) => {
      localStorage.removeItem(LINK_STORAGE_KEY);
      if (error) showConnectError(error.display_message || error.error_message || "Plaid Link closed with an error.");
    },
  };
  if (receivedRedirectUri) options.receivedRedirectUri = receivedRedirectUri;
  Plaid.create(options).open();
}

async function startPlaidLink(mode, confirmNewSlot) {
  showConnectError("");
  try {
    const data = await postJson("/connect/link-token", { mode: mode, confirm_new_slot: confirmNewSlot });
    localStorage.setItem(LINK_STORAGE_KEY, JSON.stringify({ token: data.link_token, mode: mode }));
    openLink(data.link_token, mode);
  } catch (error) {
    showConnectError(error.message);
  }
}

async function finishLink(mode, publicToken) {
  localStorage.removeItem(LINK_STORAGE_KEY);
  try {
    if (mode === "update") {
      await postJson("/connect/reconnected");  // the access token stays the same
    } else {
      await postJson("/connect/exchange", { public_token: publicToken });
    }
    window.location.href = "/settings";
  } catch (error) {
    showConnectError(error.message);
  }
}

function resumePlaidLinkAfterOAuth() {
  const saved = JSON.parse(localStorage.getItem(LINK_STORAGE_KEY) || "null");
  if (!saved) {
    showConnectError("This sign-in was not started from this browser. Start again from Settings.");
    return;
  }
  openLink(saved.token, saved.mode, window.location.href);
}

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-plaid-link]");
  if (!button) return;
  startPlaidLink(button.dataset.plaidLink, button.hasAttribute("data-confirm-new-slot"));
});
