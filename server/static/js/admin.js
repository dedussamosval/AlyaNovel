(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

  const toastNode = $("#toast");
  let toastTimer;

  function toast(message) {
    if (!toastNode || !message) return;
    toastNode.textContent = message;
    toastNode.classList.add("visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastNode.classList.remove("visible"), 4000);
  }

  const serverMessage = $("#server-message");
  if (serverMessage?.dataset.message) {
    toast(serverMessage.dataset.message);
    history.replaceState(null, "", location.pathname);
  }

    const noticeForm = $("#notice-form");
  if (noticeForm) {
    const kindSelect = $("#notice-kind");
    const versionInput = $("#notice-version");
    const titleInput = $("#notice-title");
    const bodyInput = $("#notice-body");
    const sendButton = $("#notice-send");

    const syncNotice = () => {
      const isLog = kindSelect.value === "changelog";
      $("#notice-version-wrap").hidden = !isLog;
      $("#notice-title-wrap").hidden = isLog;
      versionInput.required = isLog;
      titleInput.required = !isLog;
      bodyInput.required = isLog;
      $("#notice-body-label").textContent = isLog
        ? "Что нового (увидят в приложении)"
        : "Текст (необязательно)";
      $("#notice-preview").textContent = isLog
        ? `Доступна новая версия. ${versionInput.value.trim() || "—"}`
        : titleInput.value.trim() || "—";
    };
    noticeForm.addEventListener("input", syncNotice);
    noticeForm.addEventListener("change", syncNotice);
    syncNotice();

    noticeForm.addEventListener("submit", (event) => {
      if (!window.confirm("Отправить уведомление всем пользователям? Отозвать push будет нельзя.")) {
        event.preventDefault();
        return;
      }
      sendButton.disabled = true;           // защита от двойной отправки
    });
    window.addEventListener("pageshow", () => { sendButton.disabled = false; });
  }

  const form = $("#chapter-form");
  if (!form) return;

  const volumeSelect = $("#volume-select");
  const typeSelect = $("#chapter-type");
  const numberInput = $("#cnum");
  const codeNode = $("#chapter-code");
  const replaceWarning = $("#replace-warning");
  const ranobeFields = $("#ranobe-fields");
  const mangaFields = $("#manga-fields");
  const textArea = $("#chapter-text");
  const statsNode = $("#text-stats");
  const draftStatus = $("#draft-status");
  const imageInput = $("#manga-images");
  const previewNode = $("#manga-preview");
  const fileInfo = $("#manga-file-info");
  const saveButton = $("#save-chapter");
  const progressWrap = $("#upload-progress");
  const progressBar = $("#upload-progress-bar");
  const progressLabel = $("#upload-progress-label");

  let currentDraftKey = "";
  let draftTimer;
  let loadedText = textArea.value;
  let submitting = false;
  let objectUrls = [];

  function selectedVolume() {
    return volumeSelect.selectedOptions[0] || null;
  }

  function codeFor(kind, volume, type, number) {
    const prefix = `${kind === "ranobe" ? "R" : "M"}${String(volume).padStart(2, "0")}`;
    if (type === "prologue") return `${prefix}-P`;
    if (type === "epilogue") return `${prefix}-E`;

    const n = Number.parseInt(number, 10);
    if (!Number.isInteger(n) || n < 1) return "—";

    if (type === "extra") return `${prefix}-A${String(n).padStart(2, "0")}`;
    return `${prefix}-${String(n).padStart(2, "0")}`;
  }

  function updateDraftKey(loadDraft = false) {
    const previousKey = currentDraftKey;
    const option = selectedVolume();
    if (!option) {
      currentDraftKey = "";
      return;
    }

    const needsNumber = !["prologue", "epilogue"].includes(typeSelect.value);
    const number = needsNumber ? numberInput.value : "0";
    currentDraftKey =
      `draft:${option.value}:${typeSelect.value}:${number || "new"}`;

    if (loadDraft && currentDraftKey !== previousKey) {
      try {
        const saved = localStorage.getItem(currentDraftKey);
        textArea.value = saved ?? "";
        loadedText = textArea.value;
        updateTextStats();
        draftStatus.textContent = saved ? "Черновик восстановлен" : "";
      } catch {
        draftStatus.textContent = "Локальное хранилище недоступно";
      }
    }
  }

  function updateTextStats() {
    const text = textArea.value;
    const words = text.trim() ? text.trim().split(/\s+/u).length : 0;
    statsNode.textContent = `${text.length} символов · ${words} слов`;
  }

  function saveDraftSoon() {
    clearTimeout(draftTimer);
    draftStatus.textContent = "Черновик сохраняется…";
    draftTimer = setTimeout(() => {
      if (!currentDraftKey) return;
      try {
        localStorage.setItem(currentDraftKey, textArea.value);
        draftStatus.textContent = "Черновик сохранён";
      } catch {
        draftStatus.textContent = "Не удалось сохранить черновик";
      }
    }, 400);
  }

  function updateFormMode() {
    const option = selectedVolume();
    const isRanobe = option?.dataset.kind === "ranobe";
    ranobeFields.hidden = !isRanobe;
    mangaFields.hidden = isRanobe;

    const needsNumber = !["prologue", "epilogue"].includes(typeSelect.value);
    numberInput.disabled = !needsNumber;
    numberInput.required = needsNumber;
    if (!needsNumber) numberInput.value = "";

    updateDraftKey(true);
    updateChapterCode();
  }

  function updateChapterCode() {
    const option = selectedVolume();
    if (!option) {
      codeNode.textContent = "—";
      replaceWarning.hidden = true;
      return;
    }

    const code = codeFor(
      option.dataset.kind,
      option.dataset.volume,
      typeSelect.value,
      numberInput.value
    );
    codeNode.textContent = code;

    let existing = [];
    try {
      existing = JSON.parse(option.dataset.existing || "[]");
    } catch {
      existing = [];
    }

    const number = ["prologue", "epilogue"].includes(typeSelect.value)
      ? 0
      : Number.parseInt(numberInput.value, 10);

    const willReplace = existing.some(
      (chapter) =>
        chapter.type === typeSelect.value &&
        Number(chapter.number) === number
    );
    replaceWarning.hidden = code === "—" || !willReplace;
  }

  volumeSelect.addEventListener("change", updateFormMode);
  typeSelect.addEventListener("change", updateFormMode);
  numberInput.addEventListener("input", () => {
    updateDraftKey(true);
    updateChapterCode();
  });

  textArea.addEventListener("input", () => {
    updateTextStats();
    saveDraftSoon();
  });

let selectedImages = [];
let imagesChanged = false;
let draggedIndex = null;

function clearPreviews() {
  objectUrls.forEach((url) => URL.revokeObjectURL(url));
  objectUrls = [];
  previewNode.replaceChildren();
}

function syncInputFiles() {
  // Перекладываем выбранные файлы в том же порядке, что и миниатюры.
  const transfer = new DataTransfer();
  selectedImages.forEach((file) => transfer.items.add(file));
  imageInput.files = transfer.files;
}

function renderImagePreviews() {
  clearPreviews();

  for (const [index, file] of selectedImages.entries()) {
    const url = URL.createObjectURL(file);
    objectUrls.push(url);

    const figure = document.createElement("figure");
    figure.className = "manga-page";
    figure.draggable = true;
    figure.dataset.index = String(index);

    const image = document.createElement("img");
    image.src = url;
    image.alt = `Страница ${index + 1}`;
    image.loading = "lazy";

    const caption = document.createElement("figcaption");
    caption.textContent = `${index + 1}. ${file.name}`;

    const controls = document.createElement("div");
    controls.className = "page-controls";

    const up = document.createElement("button");
    up.type = "button";
    up.classList.add("arrow-btn", "arrow-up");
    // up.textContent = "↑";
    up.setAttribute("aria-label", `Переместить ${file.name} выше`);
    up.disabled = index === 0;
    up.addEventListener("click", () => moveImage(index, index - 1));

    const down = document.createElement("button");
    down.type = "button";
    down.classList.add("arrow-btn", "arrow-down");
    down.setAttribute("aria-label", `Переместить ${file.name} ниже`);
    down.disabled = index === selectedImages.length - 1;
    down.addEventListener("click", () => moveImage(index, index + 1));

    controls.append(up, down);
    figure.append(image, caption, controls);

    figure.addEventListener("dragstart", (event) => {
      draggedIndex = index;
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", String(index));
    });

    figure.addEventListener("dragover", (event) => {
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
    });

    figure.addEventListener("drop", (event) => {
      event.preventDefault();

      const from = draggedIndex;
      const to = Number(figure.dataset.index);
      if (from === null || from === to) return;

      moveImage(from, to);
    });

    previewNode.append(figure);
  }
}

function moveImage(from, to) {
  if (
    submitting ||
    from < 0 ||
    to < 0 ||
    from >= selectedImages.length ||
    to >= selectedImages.length
  ) {
    return;
  }

  const [file] = selectedImages.splice(from, 1);
  selectedImages.splice(to, 0, file);

  syncInputFiles();
  renderImagePreviews();
}

imageInput.addEventListener("change", () => {
  // Начальная сортировка остаётся такой же, как была на сервере.
  imagesChanged = true;
  selectedImages = [...imageInput.files].sort((a, b) =>
    a.name.localeCompare(b.name, undefined, {
      numeric: true,
      sensitivity: "base",
    })
  );

  const totalBytes = selectedImages.reduce(
    (total, file) => total + file.size,
    0
  );
  const totalMb = totalBytes / (1024 * 1024);

  fileInfo.textContent =
    `${selectedImages.length} файлов · ${totalMb.toFixed(1)} МБ · ` +
    "перетащите миниатюры или используйте стрелки";

  // Записываем в input начальный отсортированный порядок.
  syncInputFiles();
  renderImagePreviews();
});

  const searchInput = $("#chapter-search");
  searchInput?.addEventListener("input", () => {
    const query = searchInput.value.trim().toLocaleLowerCase();

    $$(".volume-card").forEach((card) => {
      const rows = $$(".chapter-row", card);
      let matchingRows = 0;

      rows.forEach((row) => {
        const matches = row.dataset.chapterSearch
          .toLocaleLowerCase()
          .includes(query);
        row.hidden = !matches;
        if (matches) matchingRows += 1;
      });

      const volumeMatches = card.dataset.volumeSearch
        .toLocaleLowerCase()
        .includes(query);

      card.hidden = Boolean(query) && !volumeMatches && matchingRows === 0;
      if (query && matchingRows > 0) card.open = true;
    });
  });

  const dialog = $("#confirm-dialog");
  let pendingDeleteForm = null;

  $$(".delete-form").forEach((deleteForm) => {
    deleteForm.addEventListener("submit", (event) => {
      if (deleteForm.dataset.confirmed === "true") {
        deleteForm.dataset.confirmed = "false";
        return;
      }

      event.preventDefault();
      pendingDeleteForm = deleteForm;
      $("#confirm-title", dialog).textContent =
        deleteForm.dataset.confirmTitle || "Подтвердите удаление";
      $("#confirm-detail", dialog).textContent =
        deleteForm.dataset.confirmDetail || "";

      if (typeof dialog.showModal === "function") {
        dialog.showModal();
      } else if (window.confirm(`${$("#confirm-title", dialog).textContent}\n${$("#confirm-detail", dialog).textContent}`)) {
        deleteForm.dataset.confirmed = "true";
        deleteForm.requestSubmit();
      }
    });
  });

  dialog.addEventListener("close", () => {
    if (dialog.returnValue === "confirm" && pendingDeleteForm) {
      pendingDeleteForm.dataset.confirmed = "true";
      pendingDeleteForm.requestSubmit();
    }
    pendingDeleteForm = null;
  });

  function restoreSaveButton() {
    submitting = false;
    saveButton.disabled = false;
    imageInput.disabled = false;
    saveButton.textContent = saveLabel();
    progressWrap.hidden = true;
    progressBar.value = 0;
  }

    // ───── Отложенная публикация ─────
  const scheduleToggle = $("#schedule-toggle");
  const scheduleFields = $("#schedule-fields");
  const publishAt = $("#publish-at");
  const scheduleSummary = $("#schedule-summary");
  const publishTz = form.dataset.publishTz || "";

  // «Настенные» часы сервера: дата без зоны парсится как локальная, а нам нужны только числа
  const clockBase = new Date(form.dataset.serverNow || Date.now());
  const clockStart = Date.now();
  const wallNow = () => new Date(clockBase.getTime() + (Date.now() - clockStart));
  const pad = (n) => String(n).padStart(2, "0");
  const toInputValue = (d) =>
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` +
    `T${pad(d.getHours())}:${pad(d.getMinutes())}`;

  function saveLabel() {
    return scheduleToggle?.checked ? "Запланировать главу" : "Сохранить главу";
  }

  function updateScheduleSummary() {
    if (!scheduleToggle.checked) return;
    const now = toInputValue(wallNow());
    const value = publishAt.value;
    publishAt.min = now;

    let error = "";
    if (!value) error = "Выберите дату и время публикации.";
    else if (value <= now) error = "Это время уже прошло — выберите время в будущем.";

    publishAt.setCustomValidity(error);   // блокирует отправку и при Ctrl+S
    scheduleSummary.classList.toggle("file-error", Boolean(error));
    scheduleSummary.textContent = error || (
      "Глава появится " +
      new Date(value).toLocaleString("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }) +
      (publishTz ? ` (${publishTz})` : "") +
      ". До этого читатели её не увидят, push уйдёт в момент публикации."
    );
  }

  function syncSchedule() {
    const on = scheduleToggle.checked;
    scheduleFields.hidden = !on;
    publishAt.disabled = !on;          // отключённое поле не попадает в FormData
    publishAt.required = on;
    if (!on) publishAt.setCustomValidity("");
    if (!submitting) saveButton.textContent = saveLabel();
    updateScheduleSummary();
  }

  function setPublishAt(date) {
    publishAt.value = toInputValue(date);
    updateScheduleSummary();
  }

  $$("[data-add-minutes]", scheduleFields).forEach((button) =>
    button.addEventListener("click", () => {
      const d = wallNow();
      d.setMinutes(d.getMinutes() + Number(button.dataset.addMinutes));
      setPublishAt(d);
    })
  );

  $$("[data-day]", scheduleFields).forEach((button) =>
    button.addEventListener("click", () => {
      const d = wallNow();
      const [h, m] = button.dataset.time.split(":").map(Number);
      d.setDate(d.getDate() + Number(button.dataset.day));
      d.setHours(h, m, 0, 0);
      setPublishAt(d);
    })
  );

  scheduleToggle.addEventListener("change", syncSchedule);
  publishAt.addEventListener("input", updateScheduleSummary);
  setInterval(updateScheduleSummary, 30000);

  $$(".publish-form").forEach((publishForm) =>
    publishForm.addEventListener("submit", (event) => {
      if (!window.confirm("Опубликовать главу сейчас? Читатели получат уведомление.")) {
        event.preventDefault();
      }
    })
  );

  function sendUpload(method, url, data, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open(method, url);
      xhr.upload.addEventListener("progress", (event) => {
        if (event.lengthComputable) onProgress(event.loaded / event.total);
      });

      xhr.addEventListener("load", () => {
        const responseUrl = new URL(xhr.responseURL || location.href);
        const isJson = (xhr.getResponseHeader("Content-Type") || "").includes("application/json");
        let body = null;
        if (isJson) {
          try {
            body = JSON.parse(xhr.responseText);
          } catch {
            // Прокси может заменить тело ошибки.
          }
        }

        if (responseUrl.pathname === "/admin/login") {
          reject(new Error("Сессия истекла. Войдите в админку в другой вкладке и повторите загрузку."));
        } else if (xhr.status >= 200 && xhr.status < 300) {
          resolve({ responseUrl, body });
        } else if (typeof body?.detail === "string") {
          reject(new Error(body.detail));
        } else if (xhr.status === 413) {
          reject(new Error("Запрос превышает лимит размера сервера или Cloudflare."));
        } else if (xhr.status === 429) {
          reject(new Error("Слишком много запросов. Повторите загрузку позже."));
        } else {
          reject(new Error(`Не удалось сохранить главу (HTTP ${xhr.status}).`));
        }
      });

      xhr.addEventListener("error", () => reject(new Error("Ошибка сети. Черновик сохранён.")));
      xhr.addEventListener("abort", () => reject(new Error("Загрузка отменена.")));
      xhr.send(data);
    });
  }

  function showProgress(fraction, page, count) {
    const percent = Math.floor(fraction * 100);
    progressBar.value = percent;
    progressLabel.textContent = page
      ? `Страница ${page} из ${count} · ${percent}%`
      : `Загружено ${percent}%`;
  }

  async function uploadManga(data, pages) {
    const uploadId = Array.from(crypto.getRandomValues(new Uint8Array(16)),
      (byte) => byte.toString(16).padStart(2, "0")).join("");
    const totalBytes = pages.reduce((total, file) => total + file.size, 0);
    let uploadedBytes = 0;

    // Последняя страница отправляется вместе с формой главы.
    data.delete("text");
    data.set("upload_id", uploadId);
    data.set("page_count", String(pages.length));

    for (const [index, file] of pages.entries()) {
      const page = index + 1;
      const isLast = page === pages.length;
      const pageData = isLast ? data : new FormData();
      pageData.append(isLast ? "images" : "image", file);
      const url = isLast ? form.action : new URL(`manga-uploads/${uploadId}/${page}`, form.action);
      const progress = (fraction) => {
        const overall = totalBytes ? (uploadedBytes + file.size * fraction) / totalBytes : 0;
        showProgress(overall, page, pages.length);
        if (isLast && fraction === 1) progressLabel.textContent = "Собираю файл манги…";
      };

      progress(0);
      let result;
      try {
        result = await sendUpload(isLast ? "POST" : "PUT", url, pageData, progress);
      } catch (error) {
        throw new Error(`Страница ${page} из ${pages.length}. ${error.message}`);
      }
      uploadedBytes += file.size;
      if (isLast) {
        if (!result.body?.redirect) throw new Error("Сервер не подтвердил сохранение манги.");
        return new URL(result.body.redirect, location.href);
      }
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (submitting) return;

    const isManga = selectedVolume()?.dataset.kind === "manga";
    const pages = isManga ? [...selectedImages] : [];
    if (isManga && pages.length === 0) {
      toast("Выберите изображения для манги.");
      return;
    }

    submitting = true;
    clearTimeout(draftTimer);
    const draftKey = currentDraftKey;
    if (draftKey) {
      try {
        localStorage.setItem(draftKey, textArea.value);
      } catch {
        // Загрузка должна работать и при отключённом localStorage.
      }
    }

    saveButton.disabled = true;
    saveButton.textContent = "Сохраняю…";
    progressWrap.hidden = false;
    progressLabel.textContent = "Подготовка загрузки…";

    // Не отключаем поля до создания FormData — их значения нужны серверу.
    const data = new FormData(form);
    data.delete(imageInput.name || "images");
    imageInput.disabled = true;
    try {
      const responseUrl = isManga
        ? await uploadManga(data, pages)
        : (await sendUpload("POST", form.action, data, showProgress)).responseUrl;
      const message = responseUrl.searchParams.get("msg") || "";

      if (message.includes("Глава сохранена")) {
        imagesChanged = false;
        if (draftKey) {
          try {
            localStorage.removeItem(draftKey);
          } catch {
            // Черновик не должен мешать переходу после успешной загрузки.
          }
        }
      }

      location.assign(responseUrl.href);
    } catch (error) {
      restoreSaveButton();
      toast(error.message);
    }
  });

  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      form.requestSubmit();
    }
  });

window.addEventListener("beforeunload", (event) => {
  const textChanged = textArea.value !== loadedText;

  if (!submitting && (textChanged || imagesChanged)) {
    event.preventDefault();
    event.returnValue = "";
  }
});

  window.addEventListener("pageshow", () => {
    restoreSaveButton();
    syncSchedule();
  });

  updateFormMode();
  updateTextStats();
  syncSchedule();
})();