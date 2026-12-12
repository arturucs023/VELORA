(() => {
  "use strict";

  const body = document.body;
  const ENDPOINTS = {
    sources: body.dataset.sourcesUrl,
    downloads: body.dataset.downloadsUrl,
    stream: body.dataset.streamUrl,
    play: body.dataset.playUrl,
    watchlist: body.dataset.watchlistUrl,
  };

  const state = {
    sources: [],
    errors: [],
    discarded: 0,
    partial: false,
    exhaustive: false,
    lastSourcesButton: null,
    context: null,
    filterLanguage: "",
    filterProvider: "",
    filterQuality: "",
    limit: 40,
    streamId: null,
    streamTimer: null,
    downloadsTimer: null,
    downloadsLoading: false,
    toastTimer: null,
    lastFocused: null,
    playerSource: null,
  };

  const PHASES = {
    preparando: "Preparando",
    alldebrid: "AllDebrid",
    descargando: "Descargando",
    completado: "Completado",
    error: "Error",
    cancelado: "Cancelado",
    listo: "Listo",
    sin_estado: "Sin estado",
    reproduciendo: "Reproduciendo",
  };

  // ------------------------------------------------------------- helpers

  function qs(selector, root = document) {
    return root.querySelector(selector);
  }

  function qsa(selector, root = document) {
    return Array.from(root.querySelectorAll(selector));
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function formatBytes(value) {
    const number = Number(value);
    if (!Number.isFinite(number) || number <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let size = number;
    let index = 0;
    while (size >= 1024 && index < units.length - 1) {
      size /= 1024;
      index += 1;
    }
    return `${index === 0 ? size.toFixed(0) : size.toFixed(1)} ${units[index]}`;
  }

  function formatSpeed(value) {
    const number = Number(value);
    if (!Number.isFinite(number) || number <= 0) return "0 B/s";
    return `${formatBytes(number)}/s`;
  }

  function phaseLabel(phase) {
    return PHASES[phase] || phase || "Sin estado";
  }

  function showToast(message, type = "") {
    const toast = qs("#toast");
    if (!toast) return;
    toast.className = `toast ${type}`.trim();
    toast.textContent = message;
    toast.hidden = false;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      toast.hidden = true;
    }, type === "error" ? 7000 : 4500);
  }

  async function postJson(url, payload) {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    let data = {};
    try {
      data = await response.json();
    } catch (_error) {
      data = {};
    }
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    return data;
  }

  function setBusy(button, busy, label) {
    if (!button) return;
    if (busy) {
      button.dataset.originalLabel = button.textContent;
      button.dataset.originalHtml = button.innerHTML;
      button.textContent = label || "Espera...";
      button.disabled = true;
    } else {
      if (button.dataset.originalHtml) {
        button.innerHTML = button.dataset.originalHtml;
      } else if (button.dataset.originalLabel) {
        button.textContent = button.dataset.originalLabel;
      }
      button.disabled = false;
    }
  }

  function replaceBrokenImage(image) {
    const poster = image.closest(".poster, .detail-poster, .download-poster");
    if (!poster) return;
    const label = String(image.alt || "")
      .replace(/^Póster de /i, "")
      .trim();
    const fallback = el("div", "poster-fallback", label ? label.charAt(0).toUpperCase() : "?");
    fallback.setAttribute("aria-hidden", "true");
    image.replaceWith(fallback);
  }

  function bindImageFallbacks(root = document) {
    qsa("img", root).forEach((image) => {
      if (image.dataset.fallbackBound) return;
      image.dataset.fallbackBound = "1";
      if (image.complete && image.naturalWidth === 0) {
        replaceBrokenImage(image);
        return;
      }
      image.addEventListener("error", () => replaceBrokenImage(image), { once: true });
    });
  }

  // -------------------------------------------------------------- sources

  function sourcePayload(source) {
    const context = state.context || {};
    return {
      magnet: source.magnet || null,
      url: source.url || null,
      name: context.title || source.filename || "",
      filename: source.filename || "",
      quality: source.quality || "",
      size: source.size || 0,
      imdb_id: context.id || "",
      season: context.season || null,
      episode: context.episode || null,
      poster: context.poster || "",
      year: context.year || "",
      direct: Boolean(source.direct),
      downloadable: source.downloadable !== false,
    };
  }

  function sourceSkeletons() {
    const fragment = document.createDocumentFragment();
    for (let index = 0; index < 3; index += 1) {
      const row = el("div", "source-row skeleton-row");
      row.setAttribute("aria-hidden", "true");
      const main = el("div", "source-main");
      main.append(el("div", "skeleton-line w70"), el("div", "skeleton-line w40"));
      const actions = el("div", "source-actions");
      actions.append(el("div", "skeleton-button"), el("div", "skeleton-button"));
      row.append(main, actions);
      fragment.append(row);
    }
    return fragment;
  }

  function openModal() {
    const modal = qs("#sources-modal");
    if (!modal) return;
    state.lastFocused = document.activeElement;
    modal.hidden = false;
    document.body.style.overflow = "hidden";
    qsa(".site-header, .page, .site-footer").forEach((node) => node.setAttribute("inert", ""));
    requestAnimationFrame(() => {
      const closeButton = qs(".modal-head [data-close-modal]", modal);
      if (closeButton) closeButton.focus();
    });
  }

  function closeModal() {
    const modal = qs("#sources-modal");
    if (!modal) return;
    modal.hidden = true;
    document.body.style.overflow = "";
    qsa(".site-header, .page, .site-footer").forEach((node) => node.removeAttribute("inert"));
    if (state.lastFocused && state.lastFocused.isConnected) {
      state.lastFocused.focus();
    }
    state.lastFocused = null;
  }

  // -------------------------------------------------------------- player

  function openPlayerModal() {
    const modal = qs("#player-modal");
    if (!modal) return;
    state.lastFocused = document.activeElement;
    modal.hidden = false;
    document.body.style.overflow = "hidden";
    qsa(".site-header, .page, .site-footer").forEach((node) =>
      node.setAttribute("inert", "")
    );
    requestAnimationFrame(() => {
      const closeButton = qs(".modal-head [data-close-player]", modal);
      if (closeButton) closeButton.focus();
    });
  }

  function destroyPlayer() {
    const frame = qs("#app-player-frame");
    if (frame) frame.src = "about:blank";
    const status = qs("#player-status");
    if (status) {
      status.hidden = true;
      status.replaceChildren();
    }
  }

  function closePlayerModal() {
    const modal = qs("#player-modal");
    if (!modal || modal.hidden) return;
    destroyPlayer();
    modal.hidden = true;
    document.body.style.overflow = "";
    qsa(".site-header, .page, .site-footer").forEach((node) =>
      node.removeAttribute("inert")
    );
    state.playerSource = null;
    if (state.lastFocused && state.lastFocused.isConnected) {
      state.lastFocused.focus();
    }
    state.lastFocused = null;
  }

  function playerLoading(message) {
    const status = qs("#player-status");
    if (!status) return;
    status.hidden = false;
    status.replaceChildren(el("strong", null, message));
  }

  function hidePlayerStatus() {
    const status = qs("#player-status");
    if (!status) return;
    status.hidden = true;
    status.replaceChildren();
  }

  function playerError(message) {
    const status = qs("#player-status");
    if (!status) return;
    status.hidden = false;
    status.replaceChildren(
      el("strong", null, "No se puede reproducir aquí"),
      el("span", null, message)
    );
  }

  function browserUnsupported(source) {
    const name = String(source.filename || source.url || "").split("?")[0];
    return /\.(mkv|avi|wmv|flv|m2ts|iso|rar|zip|7z)$/i.test(name);
  }

  function isHlsSource(source, url) {
    const type = String(source.stream_type || "").toUpperCase();
    const name = String(source.filename || "");
    return (
      type === "HLS" ||
      /\.m3u8(?:$|[?#])/i.test(url) ||
      /\.m3u8(?:$|[?#])/i.test(name)
    );
  }

  function openPlayer(source, streamUrl) {
    const url = String(streamUrl || source.url || "").trim();
    if (!url) {
      showToast("La fuente no tiene un enlace reproducible.", "error");
      return;
    }
    const modal = qs("#player-modal");
    const frame = qs("#app-player-frame");
    if (!modal || !frame) return;

    closeModal();
    destroyPlayer();
    state.playerSource = source;

    const title = source.filename || source.title || "Reproducci?n";
    qs("#player-title").textContent = title;
    qs("#player-meta").textContent = [
      source.quality,
      source.provider,
      source.addon,
      source.language_label,
    ]
      .filter(Boolean)
      .join(" ? ");
    qs("#player-hint").textContent =
      "Si el formato no es compatible con el navegador, usa VLC o Descargar.";

    openPlayerModal();

    if (browserUnsupported(source)) {
      prepareTranscode(source, url, title);
      return;
    }

    playerLoading("Cargando v\u00eddeo\u2026");
    loadPlayerUrl(url, isHlsSource(source, url) ? "HLS" : "MP4", title);
  }

  function loadPlayerUrl(url, type, title) {
    const frame = qs("#app-player-frame");
    if (!frame) return;
    const playerUrl = new URL("/static/player.html", window.location.href);
    playerUrl.searchParams.set("url", url);
    playerUrl.searchParams.set("type", type);
    playerUrl.searchParams.set("title", title);
    frame.src = playerUrl.toString();
  }

  async function prepareTranscode(source, url, title) {
    const frame = qs("#app-player-frame");
    if (!frame) return;
    qs("#player-hint").textContent =
      "Transcodificando para el navegador; si tarda demasiado, usa Abrir en VLC o Descargar.";
    playerLoading("Preparando MKV/AVI para el navegador\u2026");
    try {
      const data = await postJson("/api/transcode", {
        title,
        filename: source.filename || "",
        url: source.localPath ? "" : url,
        path: source.localPath || "",
      });
      if (!state.playerSource) return;
      loadPlayerUrl(data.playlist, "HLS", title);
      showToast(
        data.mode === "copy"
          ? "MKV preparado sin recomprimir el v\u00eddeo."
          : "V\u00eddeo convertido a H.264/AAC para el navegador."
      );
    } catch (error) {
      playerError(
        `No se pudo preparar el MKV/AVI: ${
          error.message || String(error)
        }. Puedes usar Abrir en VLC o Descargar.`
      );
    }
  }

  window.addEventListener("message", (event) => {
    if (event.origin !== window.location.origin) return;
    const modal = qs("#player-modal");
    if (!modal || modal.hidden) return;
    const data = event.data || {};
    if (data.type === "ready" || data.type === "playing") {
      hidePlayerStatus();
    } else if (data.type === "error") {
      playerError(data.message || "No se pudo reproducir este enlace.");
    }
  });

  async function playInVlc(source) {
    if (!source) return;
    closePlayerModal();
    if (source.localPath) {
      showToast("Abriendo en VLC…");
      try {
        const data = await postJson(ENDPOINTS.play, { path: source.localPath });
        showToast(data.message || "Reproduciendo.");
      } catch (error) {
        showToast(error.message || String(error), "error");
      }
      return;
    }
    showToast("Abriendo en VLC…");
    try {
      const payload = {
        ...sourcePayload(source),
        name: source.title || source.filename || "",
        browser: false,
      };
      const data = await postJson(ENDPOINTS.stream, payload);
      watchStream(data.id);
    } catch (error) {
      showToast(error.message || String(error), "error");
    }
  }

  async function openSources(button, exhaustive = false) {
    state.lastSourcesButton = button;
    state.exhaustive = exhaustive;
    state.context = {
      type: button.dataset.type || "movie",
      id: button.dataset.id || "",
      season: button.dataset.season || null,
      episode: button.dataset.episode || null,
      title: button.dataset.title || "",
      searchTitle: button.dataset.searchTitle || button.dataset.title || "",
      originalTitle: button.dataset.originalTitle || "",
      altTitles: button.dataset.altTitles || "",
      anime: button.dataset.anime === "1",
      tmdb: button.dataset.tmdb || "",
      poster: button.dataset.poster || "",
      year: button.dataset.year || "",
    };
    state.sources = [];
    state.errors = [];
    state.discarded = 0;
    state.partial = false;
    state.limit = 40;
    state.filterLanguage = exhaustive && !state.context.anime ? "es" : "";
    state.filterProvider = "";
    state.filterQuality = "";

    const language = qs("#filter-language");
    const provider = qs("#filter-provider");
    const quality = qs("#filter-quality");
    if (language) language.value = exhaustive && !state.context.anime ? "es" : "";
    if (provider) provider.value = "";
    if (quality) quality.value = "";

    qs("#sources-title").textContent = state.context.title || "Fuentes";
    const toolbar = qs("#sources-toolbar");
    if (toolbar) toolbar.hidden = true;
    const status = qs("#stream-status");
    if (status) {
      status.hidden = true;
      status.replaceChildren();
    }

    const container = qs("#sources-body");
    container.setAttribute("aria-busy", "true");
    container.replaceChildren(
      sourceSkeletons(),
      el("p", "sr-only", "Buscando fuentes…")
    );

    openModal();
    setBusy(button, true, exhaustive ? "Buscando más..." : "Buscando...");
    const exhaustiveButton = qs("#sources-exhaustive");
    if (exhaustiveButton) {
      exhaustiveButton.disabled = true;
      exhaustiveButton.textContent = exhaustive
        ? "Buscando todas las fuentes…"
        : "Búsqueda extensa (hasta 30 s)";
    }

    const params = new URLSearchParams({
      type: state.context.type,
      id: state.context.id,
    });
    if (state.context.searchTitle) params.set("title", state.context.searchTitle);
    if (state.context.originalTitle) params.set("original_title", state.context.originalTitle);
    if (state.context.altTitles) params.set("alt_titles", state.context.altTitles);
    if (state.context.anime) params.set("anime", "1");
    if (state.context.tmdb) params.set("tmdb", state.context.tmdb);
    if (state.context.year) params.set("year", state.context.year);
    if (state.context.season) params.set("season", state.context.season);
    if (state.context.episode) params.set("episode", state.context.episode);
    if (exhaustive) params.set("exhaustive", "1");

    try {
      const response = await fetch(`${ENDPOINTS.sources}?${params.toString()}`, {
        cache: "no-store",
      });
      let data = {};
      try {
        data = await response.json();
      } catch (_error) {
        data = {};
      }
      if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
      state.sources = Array.isArray(data.sources) ? data.sources : [];
      state.errors = Array.isArray(data.errors) ? data.errors : [];
      state.discarded = Number(data.discarded) || 0;
      state.partial = Boolean(data.partial);
      renderProviderOptions();
      renderSources();
    } catch (error) {
      container.replaceChildren();
      const empty = el("div", "empty-state");
      empty.append(el("h2", null, "No se pudieron buscar fuentes"));
      empty.append(el("p", null, error.message || String(error)));
      container.append(empty);
    } finally {
      container.setAttribute("aria-busy", "false");
      setBusy(button, false);
      if (exhaustiveButton) {
        exhaustiveButton.disabled = false;
        exhaustiveButton.textContent = "Búsqueda extensa (hasta 30 s)";
      }
    }
  }

  function sourceProvider(source) {
    return String(source.provider || source.addon || "Otros").trim();
  }

  function renderProviderOptions() {
    const select = qs("#filter-provider");
    if (!select) return;
    const providers = new Map();
    state.sources.forEach((source) => {
      const provider = sourceProvider(source);
      if (!provider) return;
      const addon = String(source.addon || "").trim();
      const label = addon && addon !== provider ? `${provider} · ${addon}` : provider;
      if (!providers.has(provider)) providers.set(provider, label);
    });
    const current = state.filterProvider;
    select.replaceChildren(new Option("Todos", ""));
    [...providers.entries()]
      .sort((a, b) => a[1].localeCompare(b[1], "es"))
      .forEach(([value, label]) => select.append(new Option(label, value)));
    if (providers.has(current)) {
      select.value = current;
    } else {
      state.filterProvider = "";
      select.value = "";
    }
  }

  function filteredSources() {
    return state.sources.filter((source) => {
      if (state.filterLanguage && source.language !== state.filterLanguage) return false;
      if (state.filterProvider && sourceProvider(source) !== state.filterProvider) return false;
      if (state.filterQuality && source.quality !== state.filterQuality) return false;
      return true;
    });
  }

  function renderSources() {
    const container = qs("#sources-body");
    const toolbar = qs("#sources-toolbar");
    const count = qs("#sources-count");
    const sources = filteredSources();

    if (toolbar) toolbar.hidden = state.sources.length === 0;
    if (count) {
      count.textContent = `${sources.length} de ${state.sources.length} fuentes`;
    }

    container.replaceChildren();

    if (!state.sources.length) {
      const empty = el("div", "empty-state");
      empty.append(
        el("h2", null, state.partial ? "Los proveedores tardaron demasiado" : "Sin fuentes")
      );
      empty.append(
        el(
          "p",
          null,
          state.partial
            ? "Algunos addons no respondieron a tiempo. Vuelve a abrir Fuentes en unos segundos para reintentar; mientras tanto no se muestra nada inventado."
            : state.discarded
            ? `Se descartaron ${state.discarded} fuentes por no estar en castellano, inglés o VOSE de anime. Prueba otro episodio o añade un addon con fuentes en esos idiomas.`
            : "No hay fuentes en castellano [ESP], inglés [ENG] o VOSE de anime para este título. Prueba otro episodio o revisa los addons."
        )
      );
      container.append(empty);
    } else if (!sources.length) {
      container.append(el("p", "muted", "Ninguna fuente coincide con los filtros de idioma o calidad."));
    } else {
      sources.slice(0, state.limit).forEach((source) => {
        container.append(sourceRow(source));
      });
      if (sources.length > state.limit) {
        const more = el("button", "btn ghost", `Mostrar ${Math.min(40, sources.length - state.limit)} más`);
        more.type = "button";
        more.addEventListener("click", () => {
          state.limit += 40;
          renderSources();
        });
        container.append(more);
      }
    }

    if (state.discarded) {
      container.append(
        el(
          "p",
          "language-note",
          `${state.discarded} fuentes descartadas por no ser castellano [ESP], inglés [ENG] o VOSE de anime.`
        )
      );
    }

    if (state.partial && state.sources.length) {
      container.append(
        el(
          "p",
          "language-note",
          "Algunos proveedores no respondieron a tiempo. Vuelve a abrir Fuentes para completar la lista."
        )
      );
    }

    if (state.errors.length) {
      const footer = el("div", "sources-footer");
      footer.textContent = `Addons con error: ${state.errors
        .map((item) => `${item.addon}: ${item.error}`)
        .join(" · ")}`;
      container.append(footer);
    }
  }

  function sourceRow(source) {
    const row = el("div", "source-row");
    const main = el("div", "source-main");

    const title = el("div", "source-title", source.filename || source.description || "Fuente");
    title.title = source.title || source.filename || "";
    main.append(title);

    const meta = el("div", "source-meta");
    const quality = source.quality || "?";
    meta.append(el("span", `quality-badge q${quality}`, quality));
    if (source.direct) {
      const streamLabel = source.stream_type ? `ONLINE ${source.stream_type}` : "ONLINE";
      meta.append(el("span", "stream-badge online", streamLabel));
    } else if (source.kind === "magnet") {
      meta.append(el("span", "stream-badge torrent", "TORRENT"));
    } else {
      meta.append(el("span", "stream-badge host", "HOST"));
    }
    if (source.language === "es") {
      meta.append(el("span", "lang-flag lang-es", "ESP"));
    } else if (source.language === "en") {
      meta.append(el("span", "lang-flag lang-en", "ENG"));
    } else if (source.language === "vose") {
      meta.append(el("span", "lang-flag lang-vose", "VOSE"));
    }
    if (source.size) meta.append(el("span", null, formatBytes(source.size)));
    if (source.seeders !== null && source.seeders !== undefined) {
      if (source.seeders === 0) {
        meta.append(el("span", "seed-warning", "Sin seeds"));
      } else {
        meta.append(el("span", null, `${source.seeders} seeds`));
      }
    }
    if (source.provider) meta.append(el("span", null, source.provider));
    if (source.addon) meta.append(el("span", null, source.addon));
    main.append(meta);
    row.append(main);

    const actions = el("div", "source-actions");
    const playButton = el("button", "btn small ghost");
    playButton.type = "button";
    playButton.innerHTML =
      '<svg class="btn-icon" viewBox="0 0 24 24" aria-hidden="true"><use href="#icon-play"></use></svg><span>Ver</span>';
    playButton.addEventListener("click", () => startStream(source, playButton));
    actions.append(playButton);
    if (source.downloadable !== false) {
      const downloadButton = el("button", "btn small primary");
      downloadButton.type = "button";
      downloadButton.innerHTML =
        '<svg class="btn-icon" viewBox="0 0 24 24" aria-hidden="true"><use href="#icon-download"></use></svg><span>Descargar</span>';
      downloadButton.addEventListener("click", () => startDownload(source, downloadButton));
      actions.append(downloadButton);
    }
    row.append(actions);
    return row;
  }

  async function startDownload(source, button) {
    if (source.downloadable === false) {
      showToast("Esta fuente es solo para ver en directo.", "error");
      return;
    }
    setBusy(button, true, "Añadiendo...");
    try {
      const data = await postJson(ENDPOINTS.downloads, sourcePayload(source));
      showToast(`Añadido a descargas (#${data.id}).`);
    } catch (error) {
      showToast(error.message || String(error), "error");
    } finally {
      setBusy(button, false);
    }
  }

  async function startStream(source, button) {
    if (source.direct && source.url) {
      openPlayer(source, source.url);
      return;
    }
    setBusy(button, true, "Preparando...");
    try {
      const data = await postJson(ENDPOINTS.stream, {
        ...sourcePayload(source),
        browser: true,
      });
      state.streamId = data.id;
      watchStream(data.id, "#stream-status", (payload) => {
        if (payload.stream_url) {
          openPlayer(source, payload.stream_url);
        } else {
          showToast("La fuente no devolvió un enlace reproducible.", "error");
        }
      });
    } catch (error) {
      showToast(error.message || String(error), "error");
    } finally {
      setBusy(button, false);
    }
  }

  function cloudPayload(button) {
    const name = button.dataset.name || "";
    return { url: button.dataset.url || "", name, filename: name };
  }

  async function startCloudPlay(button) {
    setBusy(button, true, "Preparando...");
    const payload = { ...cloudPayload(button), browser: true };
    try {
      const data = await postJson(ENDPOINTS.stream, payload);
      watchStream(data.id, "#cloud-status", (state) => {
        if (!state.stream_url) {
          showToast("AllDebrid no devolvió un enlace reproducible.", "error");
          return;
        }
        openPlayer(
          {
            url: payload.url,
            filename: payload.name,
            title: payload.name,
            provider: "AllDebrid",
            downloadable: true,
            direct: false,
          },
          state.stream_url
        );
      });
    } catch (error) {
      showToast(error.message || String(error), "error");
    } finally {
      setBusy(button, false);
    }
  }

  async function startCloudDownload(button) {
    setBusy(button, true, "Añadiendo...");
    try {
      const data = await postJson(ENDPOINTS.downloads, cloudPayload(button));
      showToast(`Añadido a descargas (#${data.id}).`);
    } catch (error) {
      showToast(error.message || String(error), "error");
    } finally {
      setBusy(button, false);
    }
  }

  async function saveCloudLink(button) {
    setBusy(button, true, "Guardando...");
    try {
      await postJson("/api/cloud/save", { links: [button.dataset.url] });
      showToast("Enlace guardado en AllDebrid.");
      setTimeout(() => window.location.reload(), 450);
    } catch (error) {
      showToast(error.message || String(error), "error");
      setBusy(button, false);
    }
  }

  async function deleteCloudLink(button) {
    if (!window.confirm("¿Quitar este enlace de la lista?")) return;
    setBusy(button, true, "Quitando...");
    try {
      await postJson("/api/cloud/delete", {
        links: [button.dataset.url],
        history: button.dataset.history === "1",
      });
      showToast("Enlace quitado.");
      setTimeout(() => window.location.reload(), 450);
    } catch (error) {
      showToast(error.message || String(error), "error");
      setBusy(button, false);
    }
  }

  function watchStream(streamId, boxSelector = "#stream-status", onReady = null) {
    const box = qs(boxSelector);
    let cancelButton = null;
    if (box) {
      box.hidden = false;
      box.classList.remove("ok", "error");
      box.replaceChildren();
      box.append(el("div", null, "Preparando el enlace de descarga en AllDebrid..."));
      const bar = el("div", "progress");
      const fill = el("span");
      fill.style.width = "0%";
      bar.append(fill);
      box.append(bar);
      cancelButton = el("button", "btn small ghost", "Cancelar");
      cancelButton.type = "button";
      cancelButton.addEventListener("click", async () => {
        cancelButton.disabled = true;
        try {
          await postJson(`/api/streams/${encodeURIComponent(streamId)}/cancel`, {});
        } catch (_error) {
          showToast("No se pudo cancelar la reproducción.", "error");
        }
      });
      box.append(cancelButton);
    }
    clearInterval(state.streamTimer);
    let announced = false;

    const tick = async () => {
      try {
        const response = await fetch(`/api/streams/${encodeURIComponent(streamId)}`, {
          cache: "no-store",
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        if (box) {
          const message = box.querySelector("div");
          if (message) {
            let text = `${phaseLabel(data.phase)} · ${data.message || ""}`;
            if (data.total) {
              text += ` · ${formatBytes(data.downloaded)} / ${formatBytes(data.total)}`;
            }
            message.textContent = text;
          }
          const fill = box.querySelector(".progress span");
          if (fill) fill.style.width = `${Math.round((data.progress || 0) * 100)}%`;
        }
        if (data.phase === "error") {
          clearInterval(state.streamTimer);
          if (cancelButton) cancelButton.hidden = true;
          showToast(`No se pudo reproducir: ${data.error || data.message}`, "error");
          if (box) {
            box.classList.add("error");
            box.append(el("div", "error-text", data.error || data.message || "Error"));
          }
        } else if (data.phase === "listo" || data.phase === "reproduciendo") {
          clearInterval(state.streamTimer);
          if (cancelButton) cancelButton.hidden = true;
          if (onReady) {
            if (data.stream_url) {
              announced = true;
              onReady(data);
            } else {
              showToast("La fuente no devolvió un enlace reproducible.", "error");
            }
            return;
          }
          if (!announced) {
            announced = true;
            showToast(data.message || "Reproduciendo.");
          }
          if (box) {
            box.classList.add("ok");
            box.replaceChildren(el("div", null, data.message || "Reproduciendo."));
          }
        } else if (data.phase === "cancelado") {
          clearInterval(state.streamTimer);
          if (box) box.replaceChildren(el("div", null, "Reproducción cancelada."));
        }
      } catch (error) {
        clearInterval(state.streamTimer);
        if (cancelButton) cancelButton.hidden = true;
        showToast(`Error consultando la reproducción: ${error.message}`, "error");
      }
    };

    tick();
    state.streamTimer = setInterval(tick, 2000);
  }

  // -------------------------------------------------------------- downloads

  function startDownloadsPolling() {
    if (!qs("#downloads-list")) return;
    loadDownloads();
    clearInterval(state.downloadsTimer);
    state.downloadsTimer = setInterval(() => {
      if (!document.hidden) loadDownloads();
    }, 2500);
  }

  async function loadDownloads() {
    if (state.downloadsLoading) return;
    state.downloadsLoading = true;
    try {
      const response = await fetch(ENDPOINTS.downloads, { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      renderDownloads(data);
    } catch (error) {
      const list = qs("#downloads-list");
      if (list && !list.querySelector(".download-card")) {
        list.replaceChildren(el("div", "alert error", `No se pudieron cargar las descargas: ${error.message}`));
      }
    } finally {
      state.downloadsLoading = false;
    }
  }

  function renderDownloads(data) {
    const list = qs("#downloads-list");
    if (!list) return;
    const jobs = Array.isArray(data.jobs) ? data.jobs : [];
    list.replaceChildren();
    if (!jobs.length) {
      const empty = el("div", "empty-downloads");
      empty.append(el("p", null, "No hay trabajos todavía."));
      empty.append(el("p", "muted", "Añade un magnet o un enlace de 1fichier arriba, o pulsa Descargar en una fuente."));
      list.append(empty);
      return;
    }
    jobs.forEach((job) => list.append(downloadCard(job)));
    bindImageFallbacks(list);
  }

  function downloadCard(job) {
    const card = el("article", `download-card ${job.active ? "active" : ""}`);

    const poster = el("div", "download-poster");
    if (job.poster) {
      const image = el("img");
      image.loading = "lazy";
      image.src = job.poster;
      image.alt = "";
      poster.append(image);
    } else {
      poster.textContent = (job.name || "?").slice(0, 1).toUpperCase();
    }
    card.append(poster);

    const bodyEl = el("div", "download-body");
    const titleRow = el("div", "download-title");
    titleRow.textContent = job.name || `Trabajo #${job.id}`;
    bodyEl.append(titleRow);

    const meta = el("div", "download-meta");
    meta.append(el("span", `phase-badge ${job.phase}`, phaseLabel(job.phase)));
    if (job.subtitle) meta.append(el("span", null, job.subtitle));
    if (job.quality) meta.append(el("span", null, job.quality));
    if (job.size) meta.append(el("span", null, formatBytes(job.size)));
    if (job.active && job.speed) meta.append(el("span", null, formatSpeed(job.speed)));
    if (job.active && job.total) {
      meta.append(el("span", null, `${formatBytes(job.downloaded)} / ${formatBytes(job.total)}`));
    }
    bodyEl.append(meta);

    if (job.active) {
      const percent = Math.round((job.progress || 0) * 100);
      const bar = el("div", "progress");
      bar.setAttribute("role", "progressbar");
      bar.setAttribute("aria-valuemin", "0");
      bar.setAttribute("aria-valuemax", "100");
      bar.setAttribute("aria-valuenow", String(percent));
      bar.setAttribute("aria-label", `Progreso de ${job.name || "la descarga"}`);
      const fill = el("span");
      fill.style.width = `${percent}%`;
      bar.append(fill);
      bodyEl.append(bar);
    }

    if (job.message) bodyEl.append(el("div", "download-message", job.message));
    if (job.error) bodyEl.append(el("div", "error-text", job.error));
    card.append(bodyEl);

    const actions = el("div", "download-actions");
    if (job.can_cancel) {
      actions.append(actionButton("Cancelar", "cancel", job.id, "ghost"));
    }
    if (job.can_play) {
      actions.append(actionButton("Reproducir", "play", job.id, "primary", job.path));
    }
    if (!job.active && (job.can_download || job.can_retry)) {
      const label = job.phase === "listo" ? "Descargar" : "Reintentar";
      actions.append(actionButton(label, "retry", job.id, "primary"));
    }
    actions.append(actionButton("Quitar", "remove", job.id, "ghost"));
    card.append(actions);
    return card;
  }

  function actionButton(label, action, id, variant, path) {
    const button = el("button", `btn small ${variant || "ghost"}`, label);
    button.type = "button";
    button.dataset.action = action;
    button.dataset.id = String(id);
    if (path) button.dataset.path = path;
    return button;
  }

  async function handleDownloadAction(button) {
    const action = button.dataset.action;
    const id = button.dataset.id;
    if (!action || !id) return;
    if (action === "remove") {
      if (!window.confirm("¿Quitar este trabajo del historial? No borra el archivo descargado.")) return;
    }
    setBusy(button, true);
    try {
      if (action === "cancel") {
        await postJson(`/api/downloads/${id}/cancel`, {});
        showToast("Cancelando descarga...");
      } else if (action === "retry") {
        await postJson(`/api/downloads/${id}/retry`, {});
        showToast("Descarga reanudada.");
      } else if (action === "play") {
        const data = await postJson(ENDPOINTS.play, { path: button.dataset.path || "" });
        showToast(data.message || "Reproduciendo.");
      } else if (action === "remove") {
        const response = await fetch(`/api/downloads/${id}`, { method: "DELETE" });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        showToast("Trabajo eliminado del historial.");
      }
      await loadDownloads();
    } catch (error) {
      showToast(error.message || String(error), "error");
      setBusy(button, false);
    }
  }

  // ----------------------------------------------------------------- init

  document.addEventListener("click", (event) => {
    const sourcesButton = event.target.closest(".js-sources");
    if (sourcesButton) {
      event.preventDefault();
      openSources(sourcesButton);
      return;
    }

    const playButton = event.target.closest(".js-play");
    if (playButton) {
      event.preventDefault();
      const path = playButton.dataset.path || "";
      if (!path) return;
      const filename = path.split(/[\\/]/).pop() || path;
      openPlayer({
        url: `/api/local/media?path=${encodeURIComponent(path)}`,
        filename,
        title: filename,
        provider: "Biblioteca",
        direct: true,
        downloadable: false,
        localPath: path,
      });
      return;
    }

    if (event.target.closest("#player-vlc")) {
      playInVlc(state.playerSource);
      return;
    }

    if (event.target.closest("[data-close-player]")) {
      closePlayerModal();
      return;
    }

    const cloudPlay = event.target.closest(".js-cloud-play");
    if (cloudPlay) {
      startCloudPlay(cloudPlay);
      return;
    }

    const cloudDownload = event.target.closest(".js-cloud-download");
    if (cloudDownload) {
      startCloudDownload(cloudDownload);
      return;
    }

    const cloudSave = event.target.closest(".js-cloud-save");
    if (cloudSave) {
      saveCloudLink(cloudSave);
      return;
    }

    const cloudDelete = event.target.closest(".js-cloud-delete");
    if (cloudDelete) {
      deleteCloudLink(cloudDelete);
      return;
    }

    const seasonTab = event.target.closest("[data-season-tab]");
    if (seasonTab) {
      const season = seasonTab.dataset.seasonTab;
      qsa("[data-season-tab]").forEach((tab) => tab.classList.toggle("active", tab === seasonTab));
      qsa("[data-season-panel]").forEach((panel) => {
        panel.hidden = panel.dataset.seasonPanel !== season;
      });
      return;
    }

    const actionButtonEl = event.target.closest("#downloads-list [data-action]");
    if (actionButtonEl) {
      handleDownloadAction(actionButtonEl);
      return;
    }

    if (event.target.closest("[data-close-modal]")) {
      closeModal();
    }
  });

  document.addEventListener("keydown", (event) => {
    const modal = qs("#sources-modal");
    const player = qs("#player-modal");
    const nav = qs("#primary-nav");

    if (event.key === "Escape") {
      if (player && !player.hidden) {
        closePlayerModal();
      } else if (modal && !modal.hidden) {
        closeModal();
      } else if (nav && nav.classList.contains("open")) {
        setMenu(false);
      }
      return;
    }

    const activeModal = player && !player.hidden ? player : modal;
    if (event.key !== "Tab" || !activeModal || activeModal.hidden) return;
    const focusable = qsa(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      activeModal
    ).filter((node) => node.offsetParent !== null);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });

  const header = qs("#site-header");
  const nav = qs("#primary-nav");
  const menuToggle = qs(".menu-toggle");

  function setMenu(open) {
    if (!nav || !menuToggle) return;
    nav.classList.toggle("open", open);
    menuToggle.setAttribute("aria-expanded", String(open));
    menuToggle.setAttribute("aria-label", open ? "Cerrar menú" : "Abrir menú");
    if (open && header) {
      headerHidden = false;
      header.classList.remove("header-hidden");
    }
  }

  if (menuToggle && nav) {
    menuToggle.addEventListener("click", (event) => {
      event.stopPropagation();
      setMenu(!nav.classList.contains("open"));
    });
    nav.addEventListener("click", (event) => {
      if (event.target.closest("a")) setMenu(false);
    });
    document.addEventListener("click", (event) => {
      if (nav.classList.contains("open") && !event.target.closest(".site-header")) {
        setMenu(false);
      }
    });
    window.addEventListener("resize", () => {
      if (window.innerWidth >= 1024) setMenu(false);
      headerHidden = false;
      if (header) header.classList.remove("header-hidden");
      updateHeader();
    });
  }

  let lastScrollY = window.scrollY;
  let headerHidden = false;

  function updateHeader() {
    if (!header) return;
    const current = window.scrollY;
    header.classList.toggle("scrolled", current > 8);
    const menuOpen = Boolean(nav && nav.classList.contains("open"));
    const inHeader = header.contains(document.activeElement);

    if (window.innerWidth < 1024 || menuOpen || inHeader || current <= 8) {
      headerHidden = false;
    } else if (current > 200 && current > lastScrollY + 4) {
      headerHidden = true;
    } else if (current < lastScrollY - 4) {
      headerHidden = false;
    }

    header.classList.toggle("header-hidden", headerHidden);
    lastScrollY = current;
  }

  window.addEventListener("scroll", updateHeader, { passive: true });
  header?.addEventListener("focusin", () => {
    headerHidden = false;
    header.classList.remove("header-hidden");
  });
  updateHeader();

  function setupRails() {
    const reduceMotion =
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    qsa(".card-row").forEach((row) => {
      if (row.parentElement && row.parentElement.classList.contains("rail-wrap")) return;
      const wrap = el("div", "rail-wrap");
      row.parentNode.insertBefore(wrap, row);
      wrap.append(row);

      const progress = el("div", "rail-progress");
      progress.setAttribute("aria-hidden", "true");
      const progressFill = el("span");
      progress.append(progressFill);
      wrap.append(progress);

      const prev = el("button", "rail-arrow rail-prev");
      prev.type = "button";
      prev.setAttribute("aria-label", "Desplazar carrusel a la izquierda");
      prev.innerHTML =
        '<svg class="rail-icon" viewBox="0 0 24 24" aria-hidden="true"><use href="#icon-arrow-left"></use></svg>';
      const next = el("button", "rail-arrow rail-next");
      next.type = "button";
      next.setAttribute("aria-label", "Desplazar carrusel a la derecha");
      next.innerHTML =
        '<svg class="rail-icon" viewBox="0 0 24 24" aria-hidden="true"><use href="#icon-arrow-right"></use></svg>';
      wrap.append(prev, next);

      const update = () => {
        const maxScroll = Math.max(0, row.scrollWidth - row.clientWidth);
        const hasOverflow = maxScroll > 8;
        wrap.classList.toggle("has-overflow", hasOverflow);
        prev.disabled = row.scrollLeft <= 8;
        next.disabled = row.scrollLeft >= maxScroll - 8;
        prev.classList.toggle("is-disabled", prev.disabled);
        next.classList.toggle("is-disabled", next.disabled);
        if (hasOverflow && row.scrollWidth > 0) {
          const visible = Math.min(1, row.clientWidth / row.scrollWidth);
          const left = Math.min(1 - visible, row.scrollLeft / row.scrollWidth);
          progressFill.style.width = `${Math.max(visible * 100, 8)}%`;
          progressFill.style.left = `${Math.max(0, left) * 100}%`;
        }
      };

      const scroll = (direction) => {
        row.scrollBy({
          left: direction * Math.max(row.clientWidth * 0.82, 280),
          behavior: reduceMotion ? "auto" : "smooth",
        });
      };

      prev.addEventListener("click", () => scroll(-1));
      next.addEventListener("click", () => scroll(1));
      row.addEventListener("scroll", update, { passive: true });
      if (window.ResizeObserver) {
        new ResizeObserver(update).observe(row);
      } else {
        window.addEventListener("resize", update);
      }
      requestAnimationFrame(update);
    });
  }

  function setupIntro() {
    const intro = qs("#cinema-intro");
    if (!intro) return;
    if (document.documentElement.classList.contains("intro-skip")) {
      intro.remove();
      return;
    }
    try {
      sessionStorage.setItem("velora-intro-seen", "1");
    } catch (_error) {
      // sin sessionStorage se muestra igualmente una vez
    }
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      intro.classList.add("is-leaving");
      setTimeout(() => intro.remove(), 650);
    };
    const timer = setTimeout(finish, 1400);
    intro.addEventListener("click", () => {
      clearTimeout(timer);
      finish();
    });
    document.addEventListener(
      "keydown",
      () => {
        clearTimeout(timer);
        finish();
      },
      { once: true }
    );
  }

  const exhaustiveButton = qs("#sources-exhaustive");
  if (exhaustiveButton) {
    exhaustiveButton.addEventListener("click", () => {
      if (state.lastSourcesButton && !exhaustiveButton.disabled) {
        openSources(state.lastSourcesButton, true);
      }
    });
  }

  const filterLanguage = qs("#filter-language");
  if (filterLanguage) {
    filterLanguage.addEventListener("change", () => {
      state.filterLanguage = filterLanguage.value;
      state.limit = 40;
      renderSources();
    });
  }

  const filterProvider = qs("#filter-provider");
  if (filterProvider) {
    filterProvider.addEventListener("change", () => {
      state.filterProvider = filterProvider.value;
      state.limit = 40;
      renderSources();
    });
  }

  const filterQuality = qs("#filter-quality");
  if (filterQuality) {
    filterQuality.addEventListener("change", () => {
      state.filterQuality = filterQuality.value;
      state.limit = 40;
      renderSources();
    });
  }

  const addForm = qs("#add-form");
  if (addForm) {
    addForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const submit = addForm.querySelector("button[type=submit]");
      const formData = new FormData(addForm);
      const source = String(formData.get("source") || "").trim();
      if (!source) return;
      setBusy(submit, true, "Añadiendo...");
      try {
        const data = await postJson(ENDPOINTS.downloads, {
          source,
          password: String(formData.get("password") || ""),
        });
        showToast(`Añadido a descargas (#${data.id}).`);
        addForm.reset();
        await loadDownloads();
      } catch (error) {
        showToast(error.message || String(error), "error");
      } finally {
        setBusy(submit, false);
      }
    });
  }

  const cloudSaveForm = qs("#cloud-save-form");
  if (cloudSaveForm) {
    cloudSaveForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const submit = cloudSaveForm.querySelector("button[type=submit]");
      const link = String(new FormData(cloudSaveForm).get("link") || "").trim();
      if (!link) return;
      setBusy(submit, true, "Guardando...");
      try {
        await postJson("/api/cloud/save", { links: [link] });
        showToast("Enlace guardado en AllDebrid.");
        setTimeout(() => window.location.reload(), 450);
      } catch (error) {
        showToast(error.message || String(error), "error");
        setBusy(submit, false);
      }
    });
  }

  function setupWatchActions() {
    const control = qs(".watch-control");
    if (!control) return;
    const buttons = qsa(".watch-btn", control);
    let currentStatus = control.dataset.watchStatus || "";

    const setActive = (status) => {
      currentStatus = status;
      control.dataset.watchStatus = status;
      buttons.forEach((button) => {
        const active = button.dataset.status === status;
        button.classList.toggle("active", active);
        button.setAttribute("aria-pressed", String(active));
      });
    };

    buttons.forEach((button) => {
      button.addEventListener("click", async () => {
        const status = button.dataset.status || "";
        const remove = status === currentStatus;
        buttons.forEach((item) => (item.disabled = true));
        try {
          const data = await postJson(ENDPOINTS.watchlist, {
            action: remove ? "remove" : "set",
            status,
            id: control.dataset.watchId || "",
            type: control.dataset.watchType || "",
            name: control.dataset.watchName || "",
            poster: control.dataset.watchPoster || "",
            year: control.dataset.watchYear || "",
            rating: control.dataset.watchRating || "",
            rating_source: control.dataset.watchRatingSource || "TMDB",
          });
          setActive(remove ? "" : status);
          showToast(
            remove
              ? "Quitado de Mi lista."
              : `Guardado en Mi lista · ${status === "vista" ? "Vista" : status === "pendiente" ? "Pendiente" : "Guardada"}.`
          );
          if (data && data.counts) {
            qsa("[data-watch-count]").forEach((node) => {
              const key = node.dataset.watchCount;
              if (key in data.counts) node.textContent = data.counts[key];
            });
          }
        } catch (error) {
          showToast(error.message || String(error), "error");
        } finally {
          buttons.forEach((item) => (item.disabled = false));
        }
      });
    });
  }

  function setupLibraryFilters() {
    const input = qs("#library-filter");
    if (!input) return;
    const cards = qsa(".poster-card[data-title]");
    input.addEventListener("input", () => {
      const query = input.value.trim().toLocaleLowerCase("es");
      cards.forEach((card) => {
        const title = String(card.dataset.title || "").toLocaleLowerCase("es");
        card.hidden = Boolean(query) && !title.includes(query);
      });
    });

    const tabs = qsa("[data-watch-tab]");
    const panels = qsa("[data-watch-panel]");
    tabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        const status = tab.dataset.watchTab;
        tabs.forEach((item) => {
          const active = item === tab;
          item.classList.toggle("active", active);
          item.setAttribute("aria-selected", String(active));
        });
        panels.forEach((panel) => {
          panel.hidden = panel.dataset.watchPanel !== status;
        });
      });
    });
  }

  let heroController = null;

  function setupHeroRotator() {
    const root = qs("[data-hero-rotator]");
    if (!root) {
      heroController = null;
      return;
    }
    const slides = qsa("[data-hero-slide]", root);
    if (slides.length < 2) {
      heroController = null;
      return;
    }
    const dots = qsa("[data-hero-dot]", root);
    const interval = Number(root.dataset.heroInterval) || 5000;
    let current = 0;
    let timer = null;
    let nextHtml = null;
    let loading = false;
    let waiting = false;
    let disposed = false;

    const activate = (next) => {
      current = ((next % slides.length) + slides.length) % slides.length;
      slides.forEach((slide, index) => {
        const active = index === current;
        slide.classList.toggle("is-active", active);
        slide.setAttribute("aria-hidden", String(!active));
        slide.toggleAttribute("inert", !active);
      });
      dots.forEach((dot, index) => {
        const active = index === current;
        dot.classList.toggle("is-active", active);
        dot.setAttribute("aria-current", String(active));
        dot.tabIndex = active ? 0 : -1;
      });
      if (current === slides.length - 2) prefetch();
    };

    const stop = () => {
      if (timer !== null) {
        window.clearInterval(timer);
        timer = null;
      }
    };

    const start = () => {
      stop();
      if (document.hidden) return;
      timer = window.setInterval(tick, interval);
    };

    const slideIds = () =>
      slides.map((slide) => slide.dataset.heroId || "").filter(Boolean);

    async function prefetch() {
      if (loading || nextHtml || disposed) return;
      loading = true;
      try {
        const ids = slideIds();
        const response = await fetch(
          `/api/hero?exclude=${encodeURIComponent(ids.join(","))}`,
          { cache: "no-store" }
        );
        if (!response.ok) return;
        const html = (await response.text()).trim();
        if (html && !disposed) nextHtml = html;
      } catch (_error) {
        // Se reintenta en el siguiente ciclo.
      } finally {
        loading = false;
      }
    }

    const swap = () => {
      if (!nextHtml || disposed) return false;
      const template = document.createElement("template");
      template.innerHTML = nextHtml;
      const nextRoot = template.content.firstElementChild;
      if (!nextRoot) return false;
      stop();
      disposed = true;
      root.replaceWith(nextRoot);
      nextHtml = null;
      setupHeroRotator();
      return true;
    };

    const tick = () => {
      if (current >= slides.length - 1) {
        if (swap()) return;
        if (waiting) return;
        waiting = true;
        prefetch().then(() => {
          waiting = false;
          if (!swap() && !disposed) activate(0);
        });
        return;
      }
      activate(current + 1);
    };

    dots.forEach((dot, index) => {
      dot.addEventListener("click", () => {
        activate(index);
        start();
      });
      dot.addEventListener("keydown", (event) => {
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
        event.preventDefault();
        const step = event.key === "ArrowRight" ? 1 : -1;
        const next = (index + step + dots.length) % dots.length;
        dots[next].focus();
        activate(next);
        start();
      });
    });

    heroController = { stop, start };
    activate(0);
    start();
  }

  setupWatchActions();
  setupLibraryFilters();
  setupHeroRotator();

  document.addEventListener("visibilitychange", () => {
    if (!heroController) return;
    if (document.hidden) heroController.stop();
    else heroController.start();
  });

  const refresh = qs("#refresh-downloads");
  if (refresh) {
    refresh.addEventListener("click", () => {
      loadDownloads();
      showToast("Actualizado.");
    });
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && qs("#downloads-list")) loadDownloads();
  });

  if (qs("#downloads-list")) startDownloadsPolling();

  setupIntro();
  setupRails();
  bindImageFallbacks();

  if (new URLSearchParams(window.location.search).get("saved")) {
    showToast("Ajustes guardados.");
  }
})();
