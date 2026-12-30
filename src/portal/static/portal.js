document.addEventListener("submit", event => {
  if (event.submitter) {
    event.submitter.setAttribute("aria-busy","true");
    event.submitter.textContent = "Working…";
  }
});
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
