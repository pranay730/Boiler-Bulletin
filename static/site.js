for (const form of document.querySelectorAll("form[data-confirm]")) {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
}

const copyButton = document.querySelector("#copy-caption");
if (copyButton && navigator.clipboard) {
  copyButton.hidden = false;
  copyButton.addEventListener("click", async () => {
    const caption = document.querySelector("#caption");
    const status = document.querySelector("#copy-status");
    try {
      await navigator.clipboard.writeText(caption.value);
      status.textContent = "Caption copied.";
    } catch {
      caption.select();
      status.textContent = "Caption selected. Use your keyboard or device to copy it.";
    }
  });
}

function bindReviewSwipe(reviewCard) {
  if (!reviewCard) return;
  let swipeStart;
  reviewCard.addEventListener("pointerdown", (event) => {
    if (event.pointerType === "mouse" || !event.isPrimary || event.target.closest("a")) return;
    swipeStart = { x: event.clientX, y: event.clientY, id: event.pointerId };
    reviewCard.setPointerCapture(event.pointerId);
  });
  reviewCard.addEventListener("pointercancel", () => { swipeStart = undefined; });
  reviewCard.addEventListener("pointerup", (event) => {
    if (swipeStart?.id !== event.pointerId) return;
    const dx = event.clientX - swipeStart.x;
    const dy = event.clientY - swipeStart.y;
    swipeStart = undefined;
    if (Math.abs(dx) < 80 || Math.abs(dx) < 2 * Math.abs(dy)) return;
    const action = dx > 0 ? "publish" : "reject";
    document.querySelector(`form[data-review-action="${action}"]`).requestSubmit();
  });
}

const flyerUpload = document.querySelector("[data-flyer-upload]");
if (flyerUpload) {
  const input = flyerUpload.querySelector("input[type=file]");
  const preview = flyerUpload.querySelector("[data-flyer-preview]");
  let previewUrl;
  input.addEventListener("change", () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    const file = input.files[0];
    preview.hidden = !file || !["image/jpeg", "image/png", "image/webp"].includes(file.type)
      || file.size > 5 * 1024 * 1024;
    if (preview.hidden) {
      preview.removeAttribute("src");
      previewUrl = undefined;
    } else {
      previewUrl = URL.createObjectURL(file);
      preview.src = previewUrl;
    }
  });
}

bindReviewSwipe(document.querySelector("[data-review-card]"));

let liveEvents = document.querySelector("[data-live-events]");
if (liveEvents) {
  let refreshing = false;
  async function refreshEvents() {
    if (document.hidden || refreshing || liveEvents.contains(document.activeElement)) return;
    refreshing = true;
    try {
      const response = await fetch(window.location.href, { cache: "no-store" });
      if (!response.ok || response.redirected) return;
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const updated = page.querySelector("[data-live-events]");
      if (updated && updated.innerHTML !== liveEvents.innerHTML
          && !liveEvents.contains(document.activeElement)) {
        liveEvents.replaceWith(updated);
        liveEvents = updated;
        bindReviewSwipe(liveEvents.querySelector("[data-review-card]"));
      }
    } catch {
      // Keep the visible list if the connection drops and retry on the next check.
    } finally {
      refreshing = false;
    }
  }

  window.setInterval(refreshEvents, 15000);
  window.addEventListener("focus", refreshEvents);
  document.addEventListener("visibilitychange", refreshEvents);
}
