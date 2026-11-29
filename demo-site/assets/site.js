// Tiny behaviour for the fictional demo portal: menus, reveal sections, simple navigation.
// "#menu" in the URL opens the e-File menu (used to take screenshots for the demo video).
if (location.hash === "#menu") {
  document.querySelectorAll(".menu").forEach((m) => m.classList.add("open"));
  document.querySelectorAll(".submenu").forEach((s) => s.classList.add("open"));
}
document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-toggle-menu]");
  if (t) {
    const m = t.closest(".menu");
    m.classList.toggle("open");
    e.stopPropagation();
    return;
  }
  const sub = e.target.closest("[data-toggle-sub]");
  if (sub) {
    document.getElementById(sub.dataset.toggleSub).classList.toggle("open");
    e.stopPropagation();
    return;
  }
  const rev = e.target.closest("[data-reveal]");
  if (rev) {
    document.getElementById(rev.dataset.reveal).style.display = "block";
    return;
  }
  const go = e.target.closest("[data-next]");
  if (go) {
    e.preventDefault();
    const need = go.dataset.require;
    if (need) {
      const ok = need.split(",").every((sel) => {
        const el = document.querySelector(sel);
        if (!el) return true;
        if (el.type === "checkbox") return el.checked;
        if (el.tagName === "SELECT" || el.type === "text" || el.type === "password") return el.value.trim() !== "";
        return !!document.querySelector(sel + ":checked");
      });
      if (!ok) {
        alert("Please complete the required fields first.");
        return;
      }
    }
    setTimeout(() => (location.href = go.dataset.next), 150);
    return;
  }
  if (!e.target.closest(".menu")) document.querySelectorAll(".menu.open").forEach((m) => m.classList.remove("open"));
});
