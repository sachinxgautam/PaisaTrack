document.addEventListener("DOMContentLoaded", async () => {
  const PT = window.PaisaTrack;
  const compact = document.getElementById("pref-compact");
  const motion = document.getElementById("pref-motion");
  if (!compact || !motion) return;
  compact.checked = localStorage.getItem("pt-compact") === "true";
  motion.checked = localStorage.getItem("pt-motion") === "true";
  document.documentElement.classList.toggle("reduce-motion", motion.checked);

  try {
    const result = await PT.api("/api/auth/profile");
    const user = result.user;
    document.getElementById("profile-name").textContent = user.name;
    document.getElementById("profile-email").textContent = user.email;
    document.getElementById("profile-name-field").textContent = user.name;
    document.getElementById("profile-email-field").textContent = user.email;
    document.getElementById("profile-avatar").textContent = user.name.trim().charAt(0).toUpperCase();
  } catch (error) {
    PT.toast(error.message, "error");
  }

  document.getElementById("save-preferences").addEventListener("click", (event) => {
    localStorage.setItem("pt-compact", String(compact.checked));
    localStorage.setItem("pt-motion", String(motion.checked));
    document.documentElement.classList.toggle("reduce-motion", motion.checked);
    const status = document.getElementById("preferences-status");
    status.textContent = "Preferences saved on this device.";
    PT.toast("Preferences saved.");
    const button = event.currentTarget;
    button.innerHTML = "Saved <span>✓</span>";
    window.setTimeout(() => { button.innerHTML = "Save preferences <span>✓</span>"; }, 1800);
  });
});
