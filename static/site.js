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

const shareEvent = document.querySelector("[data-share-event]");
if (shareEvent) {
  const status = document.querySelector("[data-share-status]");
  const fallback = document.querySelector("[data-share-fallback]");
  const link = fallback.querySelector("input");
  shareEvent.hidden = false;
  shareEvent.addEventListener("click", async () => {
    if (navigator.share) {
      try {
        await navigator.share({title: shareEvent.dataset.title, url: link.value});
        return;
      } catch (error) {
        if (error.name === "AbortError") return;
      }
    }
    try {
      await navigator.clipboard.writeText(link.value);
      status.textContent = "Event link copied.";
    } catch {
      fallback.hidden = false;
      link.focus();
      link.select();
      status.textContent = "Copy this link to share the event.";
    }
  });
}

const generateEventFlyer = document.querySelector("form[data-generate-event-flyer]");
generateEventFlyer?.addEventListener("submit", () => {
  const button = generateEventFlyer.querySelector("button");
  button.disabled = true;
  button.textContent = "Generating flyer…";
  generateEventFlyer.querySelector("[role=status]").textContent = "Generating flyer. This may take a moment.";
});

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
    const action = dx > 0 ? "approve" : "reject";
    document.querySelector(`form[data-review-action="${action}"]`)?.requestSubmit();
  });
}

const flyerUpload = document.querySelector("[data-flyer-upload]");
if (flyerUpload) {
  const input = flyerUpload.querySelector("input[type=file]");
  const preview = flyerUpload.querySelector("[data-flyer-preview]");
  const dropzone = flyerUpload.querySelector(".dropzone");
  const selected = flyerUpload.querySelector("[data-selected-flyer]");
  flyerUpload.querySelector("[data-replace-flyer]")?.addEventListener("click", () => input.click());
  flyerUpload.querySelector("[data-remove-flyer]")?.addEventListener("click", () => {
    input.value = "";
    input.dispatchEvent(new Event("change", {bubbles: true}));
    input.focus();
  });
  function attach(file) {
    if (!file || !/^(image\/|$)/.test(file.type)) return;
    const transfer = new DataTransfer();
    transfer.items.add(file);
    input.files = transfer.files;
    input.dispatchEvent(new Event("change", {bubbles: true}));
  }
  dropzone.addEventListener("dragover", event => {
    event.preventDefault();
    dropzone.classList.add("dragging");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragging"));
  dropzone.addEventListener("drop", event => {
    event.preventDefault();
    dropzone.classList.remove("dragging");
    attach(event.dataTransfer.files[0]);
  });
  document.addEventListener("paste", event => {
    const file = event.clipboardData?.files[0];
    if (file && file.type.startsWith("image/")) {
      event.preventDefault();
      attach(file);
    }
  });
  let previewUrl;
  input.addEventListener("change", () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    const file = input.files[0];
    input.setCustomValidity(file?.size > 5 * 1024 * 1024 ? "Choose a flyer under 5 MB." : "");
    if (!input.validity.valid) input.reportValidity();
    if (selected) {
      const show = Boolean(file && input.validity.valid);
      selected.hidden = !show;
      dropzone.hidden = show;
      flyerUpload.querySelector("#flyer-hint").hidden = show;
      selected.querySelector("[data-flyer-name]").textContent = show ? file.name : "";
    }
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
      // Keep expanded cards open when the feed refreshes.
      for (const card of liveEvents.querySelectorAll(".event-details[open]")) {
        const next = updated?.querySelector("#" + card.id);
        if (next) next.open = true;
      }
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

const summaryPanel = document.querySelector("[data-summary-url]");
if (summaryPanel) {
  const form = summaryPanel.closest("form");
  const fields = form.elements;
  const generate = summaryPanel.querySelector("[data-generate]");
  const result = summaryPanel.querySelector("[data-result]");
  const accept = summaryPanel.querySelector("[data-accept]");
  const suggestions = summaryPanel.querySelector("[data-suggestions]");
  const duplicates = form.querySelector("[data-duplicates]");
  const labels = {title: "Title", date: "Date", time: "Start time (ET)", end_time: "End time (ET)", location: "Location",
                  category: "Category", description: "Description"};
  const publicForm = form.classList.contains("submit-form");
  const extraKeys = [...form.querySelectorAll("[data-extra]")].map(el => el.name);
  const studentDetails = form.querySelector("[data-student-details]");
  const studentActions = form.querySelector("[data-student-actions]");
  const manualEntry = form.querySelector("[data-manual-entry]");
  const optionalCount = form.querySelector("[data-optional-count]");
  const moreFields = form.querySelector("[data-more]");
  const timePickers = new Map();
  for (const picker of form.querySelectorAll("[data-time-picker]")) {
    const input = picker.querySelector("input[type=time]");
    const controls = picker.querySelector("[data-time-controls]");
    const hour = controls.querySelector("[data-hour]");
    const minute = controls.querySelector("[data-minute]");
    const period = controls.querySelector("[data-period]");
    const required = input.required;
    const initialValue = input.value;
    function hasInput() {
      return Boolean(hour.value || minute.value || period.value);
    }
    function updateRequired() {
      for (const select of [hour, minute, period]) select.required = required || hasInput();
    }
    function sync() {
      if (input.value) {
        const [hours, minutes] = input.value.split(":");
        const number = Number(hours);
        hour.value = String(number % 12 || 12);
        minute.value = minutes;
        period.value = number >= 12 ? "PM" : "AM";
      } else {
        hour.value = minute.value = period.value = "";
      }
      updateRequired();
    }
    controls.addEventListener("change", event => {
      if (event.target === hour) {
        if (!hour.value) minute.value = period.value = "";
        else if (!minute.value) minute.value = "00";
      }
      if (hour.value && minute.value && period.value) {
        const hours = Number(hour.value) % 12 + (period.value === "PM" ? 12 : 0);
        input.value = `${String(hours).padStart(2, "0")}:${minute.value}`;
      } else {
        input.value = "";
      }
      updateRequired();
      input.dispatchEvent(new Event("input", {bubbles: true}));
    });
    input.type = "hidden";
    input.required = false;
    input.value = initialValue;
    picker.querySelector("label").htmlFor = hour.id;
    controls.hidden = false;
    sync();
    timePickers.set(input.name, {sync, hasInput});
  }
  function setField(key, value) {
    fields[key].value = value;
    timePickers.get(key)?.sync();
  }
  function updateOptionalCount() {
    if (!optionalCount) return;
    const count = ["description", "rsvp_url", "instagram", ...extraKeys]
      .filter(key => fields.namedItem(key).value.trim()).length;
    optionalCount.hidden = count === 0;
    optionalCount.textContent = `${count} filled`;
  }
  function revealDetails(focus = false) {
    if (!studentDetails) return;
    studentDetails.hidden = false;
    studentActions.hidden = false;
    manualEntry.hidden = true;
    if (focus) fields.title.focus();
  }
  if (studentDetails) {
    form.classList.add("is-enhanced");
    if (form.dataset.startOpen === "1") {
      revealDetails();
      moreFields.open = true;
    }
    else {
      studentDetails.hidden = true;
      studentActions.hidden = true;
      manualEntry.hidden = false;
    }
    manualEntry.addEventListener("click", () => revealDetails(true));
    form.addEventListener("invalid", event => {
      revealDetails();
      if (moreFields.contains(event.target)) moreFields.open = true;
    }, true);
    updateOptionalCount();
  }
  let revision = 0;
  let checkId = 0;
  let timer;
  function currentValues() {
    return Object.fromEntries([...Object.keys(labels), ...extraKeys, "rsvp_url"]
      .map(key => [key, fields.namedItem(key).value]));
  }
  function proposedValues() {
    const values = currentValues();
    for (const box of suggestions.querySelectorAll("input:checked")) {
      values[box.dataset.key] = box.value;
    }
    return values;
  }
  function checkDuplicates() {
    if (!duplicates) return;
    const id = ++checkId;
    clearTimeout(timer);
    duplicates.replaceChildren();
    const {title, date, time, location, organizer, rsvp_url} = proposedValues();
    if (!title && !rsvp_url && !(date && time && location)) return;
    duplicates.textContent = "Checking for duplicates…";
    timer = setTimeout(async () => {
      try {
        const body = new URLSearchParams({title, date, time, location, organizer, rsvp_url,
          csrf: fields.csrf.value, event_id: summaryPanel.dataset.event || ""});
        const response = await fetch(duplicates.dataset.duplicates, {method: "POST", body});
        if (!response.ok) throw new Error();
        const {matches} = await response.json();
        if (id !== checkId) return;
        if (publicForm && !matches.length) {
          duplicates.replaceChildren();
          return;
        }
        duplicates.textContent = matches.length ? "Possible duplicates — review before saving" : "No likely duplicates found.";
        for (const match of matches) {
          const link = document.createElement("a");
          link.href = publicForm ? "/?day=all&q=" + encodeURIComponent(match.title) : "/admin/events/" + match.id;
          link.target = "_blank";
          link.rel = "noopener";
          link.textContent = [match.title, match.starts_at.replace("T", " ") + " ET",
                              match.location, match.published ? "Published" : "Draft"].join(" · ");
          duplicates.append(link);
        }
      } catch {
        if (id === checkId) duplicates.textContent = "Duplicate check unavailable. Check the queue manually.";
      }
    }, 300);
  }
  function clearDraft() {
    revision++;
    if (generate) generate.disabled = false;
    if (rewrite) rewrite.disabled = false;
    result.textContent = "";
    result.removeAttribute("aria-busy");
    suggestions.replaceChildren();
    if (accept) accept.hidden = true;
    checkDuplicates();
  }
  const autofilled = new Set();
  fields.flyer.addEventListener("change", () => {
    if (fields.flyer.files.length) {
      for (const key of autofilled) setField(key, "");
      autofilled.clear();
      if (fields.flyer.validity.valid) revealDetails();
    }
    clearDraft();
    if (publicForm) generate.hidden = true;
    updateOptionalCount();
    if (fields.flyer.validity.valid && fields.flyer.files.length && summaryPanel.dataset.enabled !== "0") readFlyer();
  });
  fields.remove_flyer?.addEventListener("change", clearDraft);
  form.addEventListener("input", (event) => {
    autofilled.delete(event.target.name);
    updateOptionalCount();
    if (["title", "location", "date", "time", "organizer", "rsvp_url"].includes(event.target.name) ||
        suggestions.contains(event.target)) checkDuplicates();
  });
  checkDuplicates();
  const rewrite = summaryPanel.querySelector("[data-regenerate]");
  generate?.addEventListener("click", () => readFlyer());
  rewrite?.addEventListener("click", () => readFlyer(true));
  async function readFlyer(regenerate = false) {
    clearDraft();
    const current = revision;
    const body = new FormData();
    body.set("csrf", fields.csrf.value);
    if (regenerate) body.set("regenerate", "1");
    if (summaryPanel.dataset.event) body.set("event_id", summaryPanel.dataset.event);
    if (fields.flyer.files.length) body.set("flyer", fields.flyer.files[0]);
    else if (!fields.remove_flyer?.checked && summaryPanel.dataset.saved === "1") {
      body.set("event_id", summaryPanel.dataset.event);
    } else {
      result.textContent = "Upload a flyer first.";
      return;
    }
    if (generate) generate.disabled = true;
    if (rewrite) rewrite.disabled = true;
    result.setAttribute("aria-busy", "true");
    result.textContent = publicForm ? "Reading your flyer… You can fill in details while you wait." : "Reading flyer…";
    try {
      const response = await fetch(summaryPanel.dataset.summaryUrl, {method: "POST", body});
      const data = await response.json();
      if (current !== revision) return;
      if (!response.ok) {
        if (publicForm) generate.hidden = false;
        result.textContent = data.error || "Unable to read this flyer.";
        return;
      }
      if (regenerate) {
        result.textContent = data.description;
        const use = document.createElement("button");
        use.type = "button";
        use.textContent = "Use this description";
        use.onclick = () => {
          fields.description.value = data.description;
          autofilled.delete("description");
          clearDraft();
          fields.description.focus();
        };
        suggestions.append(use);
        return;
      }
      const values = data.values;
      if (publicForm) generate.hidden = true;
      for (const note of [values.date_note, values.time_note, values.qr_note]) {
        if (!note) continue;
        const row = document.createElement("p");
        row.className = "scan-note";
        row.textContent = note;
        suggestions.append(row);
      }
      for (const match of data.image_matches || []) {
        const link = document.createElement("a");
        link.href = publicForm ? "/?day=all&q=" + encodeURIComponent(match.title) : "/admin/events/" + match.id;
        link.textContent = "Similar flyer · " + match.title + (match.rejected ? " (rejected)" : "");
        link.target = "_blank";
        link.rel = "noopener";
        suggestions.append(link);
      }
      function fill(key, value) {
        if (value && !fields[key].value && !timePickers.get(key)?.hasInput()) {
          setField(key, value);
          autofilled.add(key);
        }
      }
      for (const key of ["title", "location", "category", "description", "rsvp_url", ...extraKeys]) fill(key, values[key]);
      if (!publicForm && extraKeys.some(key => values[key])) moreFields.open = true;
      const past = values.date && values.date < data.today;
      if (!past) fill("date", values.date);
      fill("time", values.time);
      if (fields.time.value === values.time) fill("end_time", values.end_time);
      const existing = currentValues();
      const missing = ["title", "date", "time", "location", "category"].filter(key => !existing[key]);
      result.textContent = publicForm
        ? (missing.length ? "Flyer read. Complete the remaining event details below." : "Flyer read. Review your event details below.")
        : "Flyer scanned. Check the details below and correct anything that looks wrong.";
      updateOptionalCount();
      for (const [key, label] of Object.entries(labels)) {
        const value = values[key];
        if ((!value && existing[key]) || (["end_time", "description"].includes(key) && !value)) continue;
        if (publicForm && !value && key !== "date") continue;
        if (value && value === existing[key] && !(key === "date" && past)) continue;
        if (accept && value && !(key === "date" && past) && existing[key]) {
          const row = document.createElement("label");
          const box = document.createElement("input");
          box.type = "checkbox";
          box.dataset.key = key;
          box.value = value;
          row.className = "check";
          row.append(box, "Replace " + label.toLowerCase() + " with " + value);
          suggestions.append(row);
          accept.hidden = false;
        } else {
          const row = document.createElement("p");
          row.className = "error";
          if (key === "date" && !value && values.date_note) continue;
          row.textContent = value ? label + " on flyer · " + value +
            (key === "date" && past ? " (past date)" : " — verify manually.")
            : key === "date" && values.date_text
              ? "Flyer reads “" + values.date_text + "”. Confirm the full date, including the year."
              : label + " missing or unclear. Verify manually.";
          suggestions.append(row);
        }
      }
      checkDuplicates();
    } catch {
      if (publicForm && current === revision) generate.hidden = false;
      if (current === revision) result.textContent = "Check your connection and sign-in, then retry.";
    } finally {
      if (current === revision) result.removeAttribute("aria-busy");
      if (rewrite && current === revision) rewrite.disabled = false;
      if (generate && current === revision) generate.disabled = false;
    }
  }
  accept?.querySelector("button").addEventListener("click", () => {
    const values = proposedValues();
    for (const key of ["title", "location", "category", "description"]) fields[key].value = values[key];
    for (const key of ["date", "time", "end_time"]) setField(key, values[key]);
    result.textContent = values.date && values.time ? "Review the details below before saving."
      : "Complete the missing date or start time before saving.";
    suggestions.querySelectorAll("input").forEach(box => { box.checked = false; });
    checkDuplicates();
    fields.title.focus();
  });
}

const previewButton = document.querySelector("[data-preview]");
if (previewButton) {
  const dialog = document.querySelector(".preview-dialog");
  const form = previewButton.form;
  const previewSubmit = dialog.querySelector("[data-preview-submit]");
  const submitButtons = form.querySelectorAll("[data-submit-event]");
  dialog.querySelector("[data-close]").onclick = () => dialog.close();
  previewButton.onclick = async () => {
    if (!form.reportValidity()) return;
    const card = dialog.querySelector("[data-card]");
    card.textContent = "Building preview…";
    previewSubmit.hidden = true;
    dialog.showModal();
    try {
      const response = await fetch(previewButton.dataset.preview, {method: "POST", body: new FormData(form)});
      if (response.ok) {
        const doc = new DOMParser().parseFromString(await response.text(), "text/html");
        const article = doc.querySelector("article");
        if (!article) throw new Error();
        card.replaceChildren(article);
        previewSubmit.hidden = false;
      } else {
        card.textContent = (await response.json()).error;
      }
    } catch {
      card.textContent = "Preview unavailable. Check your connection and file size.";
    }
  };
  form.addEventListener("submit", () => submitButtons.forEach(button => { button.disabled = true; }));
  window.addEventListener("pageshow", () => submitButtons.forEach(button => { button.disabled = false; }));
}
