document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("auth-form");
  if (!form) return;
  const message = document.getElementById("auth-message");
  const mode = form.dataset.mode;

  form.querySelector("[data-password-toggle]")?.addEventListener("click", (event) => {
    const input = form.elements.password;
    const button = event.currentTarget;
    const visible = input.type === "password";
    input.type = visible ? "text" : "password";
    button.textContent = visible ? "Hide" : "Show";
    button.setAttribute("aria-label", visible ? "Hide password" : "Show password");
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    message.textContent = "";
    message.classList.remove("is-error");
    form.querySelectorAll(".field-error").forEach((item) => { item.textContent = ""; });
    const values = Object.fromEntries(new FormData(form).entries());
    if (mode === "register" && !values.name.trim()) {
      form.querySelector('[data-error="name"]').textContent = "Enter your name.";
      return;
    }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(values.email.trim())) {
      form.querySelector('[data-error="email"]').textContent = "Enter a valid email address.";
      return;
    }
    if (values.password.length < 8 || values.password.length > 128) {
      form.querySelector('[data-error="password"]').textContent = "Use between 8 and 128 characters.";
      return;
    }

    const button = form.querySelector('[type="submit"]');
    PaisaTrack.setButtonBusy(button, true, mode === "register" ? "Creating account…" : "Signing in…");
    try {
      await PaisaTrack.api(`/api/auth/${mode}`, { method: "POST", body: values });
      location.assign("/dashboard");
    } catch (error) {
      message.textContent = error.message;
      message.classList.add("is-error");
      PaisaTrack.setButtonBusy(button, false);
    }
  });
});
