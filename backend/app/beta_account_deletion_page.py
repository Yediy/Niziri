"""Small, no-tracker browser entry point for isolated Niziri account testing."""
import base64
import hashlib

from fastapi.responses import HTMLResponse

_SCRIPT = """
const form = document.getElementById("delete-form");
const status = document.getElementById("status");
const button = document.getElementById("submit-delete");
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (button.disabled || !form.reportValidity()) return;
  button.disabled = true;
  status.textContent = "Verifying and deleting your test account…";
  let refreshToken;
  try {
    const login = await fetch("/login", {
      method: "POST", credentials: "omit", cache: "no-store",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({email: form.elements.email.value.trim(), password: form.elements.password.value}),
    });
    form.elements.password.value = "";
    if (!login.ok) {
      status.textContent = login.status === 429
        ? "Too many attempts. Please wait and try again."
        : "Could not sign in. Check your test account email and password.";
      return;
    }
    const tokens = await login.json();
    refreshToken = tokens.refresh_token;
    const result = await fetch("/me", {
      method: "DELETE", credentials: "omit", cache: "no-store",
      headers: {"Authorization": "Bearer " + tokens.access_token},
    });
    if (!result.ok) {
      status.textContent = "Deletion did not complete. Please contact Niziri support.";
      return;
    }
    refreshToken = undefined;
    form.reset();
    form.hidden = true;
    status.textContent = "Your Niziri test account was deleted.";
  } catch {
    status.textContent = "The request could not be confirmed. Sign in again to check, or contact Niziri support.";
  } finally {
    form.elements.password.value = "";
    if (refreshToken) {
      fetch("/logout", {
        method: "POST", credentials: "omit", cache: "no-store",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({refresh_token: refreshToken}),
      }).catch(() => {});
    }
    button.disabled = false;
  }
});
""".strip()
_HASH = base64.b64encode(hashlib.sha256(_SCRIPT.encode()).digest()).decode()


def deletion_page() -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Delete your Niziri test account</title>
<h1>Delete your Niziri test account</h1>
<p>Use the same email and password as your Android test account. You don't need the app installed.
This page cannot delete a live Niziri account.</p>
<p>Deleting your test account removes access and erases its saved profile from the active test database.
This cannot be undone.</p>
<noscript>JavaScript is needed to complete the request on this page. Contact Niziri support for help.</noscript>
<form method="post" id="delete-form">
<p><label>Email <input name="email" autocomplete="username" type="email" maxlength="254" required></label></p>
<p><label>Password <input name="password" type="password" autocomplete="current-password" maxlength="72" required></label></p>
<p><label><input type="checkbox" name="confirmation" required> Permanently delete my test account</label></p>
<button id="submit-delete" type="submit">Delete test account</button>
</form>
<p id="status" role="status" aria-live="polite"></p>
<p><a href="https://niziri.com/contact">Niziri support</a></p>
<script>{_SCRIPT}</script></html>""",
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": f"default-src 'none'; script-src 'sha256-{_HASH}'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Robots-Tag": "noindex, nofollow",
        },
    )
