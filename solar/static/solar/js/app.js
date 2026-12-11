// Confirmation dialog: a form with data-confirm="Message" asks before it submits (same as the NPD app).
(function () {
  const dialog = document.getElementById("confirm-dialog");
  if (!dialog) return;
  const title = dialog.querySelector("[data-title]");
  const text = dialog.querySelector("[data-text]");
  const ok = dialog.querySelector("[data-ok]");
  let pending = null;
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!form.matches("form[data-confirm]") || form.dataset.confirmed === "1") return;
    event.preventDefault();
    title.textContent = form.dataset.confirmTitle || "Please confirm";
    text.textContent = form.dataset.confirm;
    ok.textContent = form.dataset.confirmOk || "Confirm";
    ok.className = form.dataset.confirmDanger ? "btn danger" : "btn";
    pending = form;
    dialog.showModal();
  });
  dialog.addEventListener("close", () => {
    if (dialog.returnValue === "ok" && pending) {
      pending.dataset.confirmed = "1";
      pending.requestSubmit();
    }
    pending = null;
  });
})();

// Filter forms with data-autosubmit submit when a select or date changes.
document.querySelectorAll("form[data-autosubmit]").forEach((form) => {
  form.addEventListener("change", (event) => {
    if (event.target.matches("select, input[type=checkbox], input[type=date]")) form.requestSubmit();
  });
});

// Click a photo with data-full to see it large.
document.addEventListener("click", (e) => {
  const img = e.target.closest("[data-full]");
  if (!img) return;
  e.preventDefault();
  const lb = document.querySelector(".lightbox");
  lb.querySelector("img").src = img.getAttribute("data-full");
  lb.style.display = "flex";
});
document.querySelector(".lightbox")?.addEventListener("click", function () { this.style.display = "none"; });

// Phone photos are 3-8 MB: shrink them in the browser (max 1600 px, JPEG) before upload.
// A photo the browser cannot read (e.g. HEIC on some phones) is sent as it is.
async function shrink(file) {
  if (!file.type.startsWith("image/") || file.size < 400 * 1024) return file;
  try {
    const bmp = await createImageBitmap(file);
    const s = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas");
    c.width = Math.round(bmp.width * s); c.height = Math.round(bmp.height * s);
    c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
    const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.82));
    if (!blob || blob.size >= file.size) return file;
    return new File([blob], file.name.replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg" });
  } catch (err) { return file; }
}
document.querySelectorAll("input[type=file][data-compress]").forEach((input) => {
  const preview = document.createElement("div");
  preview.className = "thumbs preview";
  input.after(preview);
  input.addEventListener("change", async () => {
    const btns = input.form.querySelectorAll("button[type=submit]");
    btns.forEach((b) => { b.disabled = true; });
    preview.innerHTML = '<span class="muted small">Preparing photos...</span>';
    const dt = new DataTransfer();
    for (const f of input.files) dt.items.add(await shrink(f));
    input.files = dt.files;
    preview.innerHTML = "";
    for (const f of input.files) {
      const im = document.createElement("img");
      im.src = URL.createObjectURL(f);
      im.title = f.name + " (" + Math.round(f.size / 1024) + " KB)";
      preview.appendChild(im);
    }
    btns.forEach((b) => { b.disabled = false; });
  });
});

// Upload forms: show "Uploading..." so nobody presses Save twice.
document.querySelectorAll("form[data-busy]").forEach((f) => {
  f.addEventListener("submit", () => {
    setTimeout(() => f.querySelectorAll("button[type=submit]").forEach((b) => { b.disabled = true; b.textContent = "Uploading..."; }), 0);
  });
});
