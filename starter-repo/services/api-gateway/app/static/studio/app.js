/* FrameDen Studio: UI tanpa build. Semua teks pengguna dirender lewat textContent (bukan innerHTML). */
(() => {
  "use strict";

  const API = "/api/v1";
  const SAMPLE_SCRIPT =
    "Selamat datang di FrameDen Studio. Hari ini kita belajar membuat suara narasi sendiri.\n\n" +
    "Harganya Rp250.500 atau diskon 15%. Pakai API dan UI/UX terbaik untuk proyek kamu!\n\n" +
    "Terima kasih sudah menonton. Sampai jumpa di video berikutnya.";

  // ------------------------------------------------------------------ util
  const $ = (sel, el = document) => el.querySelector(sel);

  function append(el, children) {
    for (const c of children) {
      if (c === null || c === undefined || c === false) continue;
      if (Array.isArray(c)) append(el, c);
      else el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
  }

  /** Seperti replaceChildren tetapi mengabaikan null/false. */
  function setKids(el, ...children) {
    el.replaceChildren();
    append(el, children);
  }

  /** Pembuat elemen kecil. Props: class, on<event>, style (string), dataset, atau properti/atribut biasa. */
  function h(tag, props, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "style") el.style.cssText = v;
      else if (k === "dataset") Object.assign(el.dataset, v);
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k.includes("-")) el.setAttribute(k, v === true ? "" : v);
      else if (k in el) el[k] = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    append(el, children);
    return el;
  }

  const fmtSec = (ms) => (ms / 1000).toFixed(1).replace(".", ",") + " dtk";
  const fmtDur = (s) => s.toFixed(1).replace(".", ",") + " dtk";
  const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function toast(message, kind = "info") {
    const el = h("div", { class: `toast ${kind}` }, message);
    $("#toasts").append(el);
    setTimeout(() => el.remove(), kind === "error" ? 9000 : 4500);
  }

  function detailText(data) {
    if (!data) return "";
    const d = data.detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((i) => String(i.msg || "").replace(/^Value error, /, "")).filter(Boolean).join("; ");
    return "";
  }

  async function api(path, { method = "GET", json, form } = {}) {
    const opt = { method, headers: {} };
    if (json !== undefined) {
      opt.headers["Content-Type"] = "application/json";
      opt.body = JSON.stringify(json);
    }
    if (form) opt.body = form;
    let res;
    try {
      res = await fetch(API + path, opt);
    } catch {
      throw new Error("Tidak bisa menghubungi server. Pastikan API berjalan.");
    }
    if (res.status === 204) return null;
    const isJson = (res.headers.get("content-type") || "").includes("json");
    const data = isJson ? await res.json() : null;
    if (!res.ok) {
      const err = new Error(detailText(data) || `Permintaan gagal (${res.status}).`);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  async function guarded(fn) {
    try {
      return await fn();
    } catch (e) {
      toast(e.message || "Terjadi kesalahan.", "error");
      return undefined;
    }
  }

  const assetUrl = (id) => `${API}/assets/${encodeURIComponent(id)}/download`;

  // ------------------------------------------------------------------ dialog
  function modal({ title, body, actions }) {
    return new Promise((resolve) => {
      const dlg = h("dialog", { "aria-label": title });
      const close = (val) => {
        dlg.close();
        dlg.remove();
        resolve(val);
      };
      const foot = h(
        "div",
        { class: "dlg-foot" },
        actions.map((a) => {
          const btn = h("button", { class: `btn ${a.kind || ""}`, type: "button" }, a.label);
          btn.addEventListener("click", async () => {
            if (a.onClick) {
              btn.disabled = true;
              const keep = await a.onClick({ close, btn });
              btn.disabled = false;
              if (keep === "keep-open") return;
            }
            close(a.value);
          });
          return btn;
        }),
      );
      dlg.append(h("div", { class: "dlg-body" }, h("h2", null, title), body), foot);
      dlg.addEventListener("cancel", () => resolve(undefined));
      dlg.addEventListener("close", () => dlg.remove());
      document.body.append(dlg);
      dlg.showModal();
      const first = $("input, select, textarea", dlg);
      if (first) first.focus();
    });
  }

  const confirmBox = (title, text, okLabel = "Lanjutkan", danger = false) =>
    modal({
      title,
      body: h("p", { class: "muted", style: "margin:0" }, text),
      actions: [
        { label: "Batal", value: false },
        { label: okLabel, kind: danger ? "danger" : "primary", value: true },
      ],
    });

  // ------------------------------------------------------------------ state
  const S = {
    voices: [],
    projects: [],
    project: null, // detail proyek (dengan blocks)
    status: new Map(), // block_id -> BlockSynthesisState
    counts: { total: 0, ready: 0, queued: 0, failed: 0, missing: 0 },
    queuedSince: new Map(),
    poll: null,
    token: 0, // menggagalkan callback lama saat pindah halaman
    healthOk: null,
    worker: { online: null, backend: null },
  };

  const voiceName = (id) => (S.voices.find((v) => v.id === id) || {}).name || "(suara dihapus)";

  // ------------------------------------------------------------------ shell
  const logoSvg = () => {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 32 32");
    const p = document.createElementNS(ns, "path");
    p.setAttribute("d", "M7 18v-4m4 7V11m4 11V10m4 10V12m4 6v-4");
    p.setAttribute("stroke", "#1a1300");
    p.setAttribute("stroke-width", "2.6");
    p.setAttribute("stroke-linecap", "round");
    p.setAttribute("fill", "none");
    svg.append(p);
    return svg;
  };

  const ICONS = {
    home: "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10",
    mic: "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3",
    book: "M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2zM4 19V5",
    menu: "M4 6h16M4 12h16M4 18h16",
    sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
    moon: "M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z",
  };
  function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.8");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    const p = document.createElementNS(ns, "path");
    p.setAttribute("d", ICONS[name]);
    svg.append(p);
    return svg;
  }

  function applyTheme(t) {
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem("fds-theme", t); } catch {}
    const b = $("#theme-btn");
    if (b) {
      b.replaceChildren(icon(t === "dark" ? "sun" : "moon"));
      b.setAttribute("aria-label", t === "dark" ? "Pakai tema terang" : "Pakai tema gelap");
    }
  }
  const initialTheme = () => {
    try { const t = localStorage.getItem("fds-theme"); if (t) return t; } catch {}
    return matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  };
  const closeNav = () => delete document.body.dataset.nav;

  function buildShell() {
    const app = $("#app");
    app.replaceChildren(
      h(
        "div",
        { class: "shell" },
        h(
          "aside",
          { class: "sidebar", "aria-label": "Navigasi" },
          h("a", { class: "brand", href: "#/" }, h("span", { class: "logo" }, logoSvg()), h("span", null, "FrameDen Studio", h("small", null, "Audio"))),
          h("p", { class: "nav-label" }, "Menu"),
          h(
            "nav",
            { class: "sidenav", "aria-label": "Navigasi utama" },
            h("a", { href: "#/", id: "nav-home" }, icon("home"), "Beranda"),
            h("a", { href: "#/voices", id: "nav-voices" }, icon("mic"), "Voice Vault"),
            h("a", { href: "/docs", target: "_blank", rel: "noopener" }, icon("book"), "API Docs ↗"),
          ),
          h("p", { class: "nav-label" }, "Proyek"),
          h("ul", { class: "proj-list", id: "proj-list" }),
          h("div", { class: "side-foot" }, h("button", { class: "btn primary wide", id: "new-project", type: "button", onclick: newProjectDialog }, "+ Proyek baru")),
        ),
        h(
          "div",
          { class: "content" },
          h(
            "header",
            { class: "topbar" },
            h("button", { class: "btn ghost icon-btn menu-btn", type: "button", "aria-label": "Buka menu", onclick: () => (document.body.dataset.nav = "open") }, icon("menu")),
            h("h1", { id: "page-title" }, "Beranda"),
            h("div", { class: "spacer" }),
            h("span", { class: "worker-pill", id: "worker-pill", hidden: true }),
            h("div", { class: "health", id: "health", "data-ok": "unknown" }, h("span", { class: "dot" }), h("span", { id: "health-text" }, "Memeriksa…")),
            h("button", { class: "btn ghost icon-btn", id: "theme-btn", type: "button", onclick: () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark") }),
          ),
          h("main", { id: "main", tabIndex: -1 }),
        ),
        h("div", { class: "scrim", onclick: closeNav }),
      ),
    );
    applyTheme(initialTheme());
    app.addEventListener("click", (e) => { if (e.target.closest(".sidebar a")) closeNav(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeNav(); });
  }

  function paintSidebar(activeId) {
    const ul = $("#proj-list");
    ul.replaceChildren();
    if (!S.projects.length) ul.append(h("li", { class: "proj-empty" }, "Belum ada proyek."));
    for (const p of S.projects) {
      const a = h("a", { href: `#/p/${p.id}`, title: p.title }, h("span", { class: "t" }, p.title), h("span", { class: "n" }, `${p.block_count}`));
      if (p.id === activeId) a.setAttribute("aria-current", "page");
      ul.append(h("li", null, a));
    }
  }

  function paintNav(route) {
    for (const [id, name] of [["nav-home", "home"], ["nav-voices", "voices"]]) {
      const a = $("#" + id);
      if (route === name) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    }
    const t = $("#page-title");
    if (t) t.textContent = route === "voices" ? "Voice Vault" : route === "project" ? "Proyek" : "Beranda";
  }

  async function checkHealth() {
    let ok = false;
    try {
      ok = (await fetch("/health")).ok;
    } catch {
      ok = false;
    }
    S.healthOk = ok;
    const el = $("#health");
    if (el) {
      el.dataset.ok = String(ok);
      $("#health-text").textContent = ok ? "API terhubung" : "API tidak terjangkau";
    }
  }

  async function checkWorker() {
    try {
      const res = await fetch("/api/v1/system/worker");
      S.worker = res.ok ? await res.json() : { online: null, backend: null };
    } catch {
      S.worker = { online: null, backend: null };
    }
    const pill = $("#worker-pill");
    if (pill) {
      const mock = S.worker.online && S.worker.backend === "mock";
      const off = S.worker.online === false;
      pill.hidden = !(mock || off);
      pill.dataset.kind = off ? "off" : "mock";
      pill.textContent = off ? "Worker TTS mati" : "Suara uji (bukan suara asli)";
      pill.title = off
        ? "Tidak ada worker yang mengambil job render. Jalankan scripts/dev.sh."
        : "Worker memakai TTS_BACKEND=mock: hasil render hanya nada 'bip' untuk menguji alur. Untuk suara kloning asli, pakai engine VoxCPM2 (lihat README worker).";
    }
    paintBanners();
  }

  async function refreshLists() {
    const [voices, projects] = await Promise.all([api("/voices"), api("/projects")]);
    S.voices = voices;
    S.projects = projects;
  }

  // ------------------------------------------------------------------ router
  function parseRoute() {
    const hash = location.hash || "#/";
    const m = hash.match(/^#\/p\/([^/?#]+)/);
    if (m) return { name: "project", id: decodeURIComponent(m[1]) };
    if (hash.startsWith("#/voices")) return { name: "voices" };
    return { name: "home" };
  }

  async function route() {
    const token = ++S.token;
    stopPolling();
    const r = parseRoute();
    paintNav(r.name);
    const main = $("#main");
    main.replaceChildren(h("div", { class: "page" }, h("div", { class: "skeleton" })));
    try {
      await refreshLists();
    } catch (e) {
      main.replaceChildren(h("div", { class: "page" }, h("div", { class: "notice bad" }, e.message)));
      return;
    }
    if (token !== S.token) return;
    paintSidebar(r.name === "project" ? r.id : null);
    main.scrollTop = 0;
    if (r.name === "voices") viewVoices(token);
    else if (r.name === "project") await viewProject(r.id, token);
    else viewHome();
  }

  // ------------------------------------------------------------------ home
  function viewHome() {
    const hasVoice = S.voices.length > 0;
    const hasProject = S.projects.length > 0;
    const hasBlocks = S.projects.some((p) => p.block_count > 0);
    const steps = [
      { n: 1, done: hasVoice, title: "Tambahkan suara Anda", text: "Unggah rekaman WAV beserta transkripnya ke Voice Vault. Cukup sekali; dipakai di semua proyek.", cta: h("a", { class: "btn small", href: "#/voices" }, hasVoice ? "Kelola suara" : "Buka Voice Vault") },
      { n: 2, done: hasProject, title: "Buat proyek", text: "Satu proyek = satu video/narasi. Pilih rasio layar dan suara bawaan.", cta: h("button", { class: "btn small", type: "button", onclick: newProjectDialog }, "Proyek baru") },
      { n: 3, done: hasBlocks, title: "Tempel naskah dan render", text: "Naskah dipecah per kalimat. Edit satu kalimat, hanya kalimat itu yang dirender ulang.", cta: hasProject ? h("a", { class: "btn small", href: `#/p/${S.projects[0].id}` }, "Buka proyek terakhir") : null },
    ];
    const next = steps.find((s) => !s.done);
    $("#main").replaceChildren(
      h(
        "div",
        { class: "page" },
        h("section", { class: "hero" }, h("h1", null, "Studio narasi dengan suara Anda sendiri"), h("p", null, "Ubah naskah menjadi audio siap unggah: dipecah per kalimat, dirender dengan cache, lalu diratakan ke −14 LUFS lengkap dengan takarir .srt.")),
        h(
          "div",
          { class: "stats" },
          [
            ["Suara tersimpan", S.voices.length, "Voice Vault"],
            ["Proyek", S.projects.length, "Total proyek"],
            ["Blok narasi", S.projects.reduce((n, p) => n + p.block_count, 0), "Di semua proyek"],
          ].map(([label, value, note]) => h("div", { class: "card stat" }, h("small", null, label), h("b", null, String(value)), h("span", null, note))),
        ),
        h(
          "div",
          { class: "steps" },
          steps.map((s) =>
            h("div", { class: "card step", dataset: { done: String(s.done), next: String(next === s) } }, h("div", { class: "no" }, s.done ? "✓" : String(s.n)), h("div", null, h("h3", null, s.title), h("p", null, s.text)), s.cta),
          ),
        ),
        S.healthOk === false ? h("div", { class: "notice bad" }, h("span", null, h("b", null, "API tidak terjangkau. "), "Jalankan server API terlebih dahulu.")) : null,
      ),
    );
  }

  // ------------------------------------------------------------------ voices
  function viewVoices(token) {
    const form = {
      file: null,
      duration: null,
    };
    const engineSel = h("select", { id: "v-engine" }, h("option", { value: "voxcpm" }, "VoxCPM2 (referensi 3–30 detik, mendukung Bahasa Indonesia)"), h("option", { value: "gpt_sovits" }, "GPT-SoVITS (referensi 3–10 detik)"), h("option", { value: "openvoice" }, "OpenVoice (referensi 3–30 detik)"));
    const nameIn = h("input", { type: "text", id: "v-name", placeholder: "mis. Narasi Santai", maxLength: 150, autocomplete: "off" });
    const textIn = h("textarea", { id: "v-text", rows: 3, placeholder: "Tulis persis apa yang diucapkan di rekaman, kata per kata." });
    const speedIn = h("input", { type: "number", id: "v-speed", min: 0.75, max: 1.5, step: 0.05, value: 1.0 });
    const info = h("div", { class: "file-info muted", "aria-live": "polite" });
    const fileIn = h("input", { type: "file", id: "v-file", accept: ".wav,audio/wav,audio/x-wav" });
    const dz = h("label", { class: "dropzone", for: "v-file" }, h("strong", null, "Pilih file WAV"), h("span", null, "atau seret ke sini"), fileIn);
    const submit = h("button", { class: "btn primary", type: "submit" }, "Simpan ke Voice Vault");

    const limit = () => (engineSel.value === "gpt_sovits" ? 10 : 30);

    function validateLocal() {
      info.className = "file-info muted";
      if (!form.file) {
        info.textContent = "";
        return;
      }
      if (form.duration === null) {
        info.textContent = `${form.file.name}: membaca durasi…`;
        return;
      }
      const d = form.duration;
      if (d < 3) {
        info.className = "file-info bad";
        info.textContent = `${form.file.name}: ${fmtDur(d)}, terlalu pendek (minimal 3 detik).`;
      } else if (d > limit()) {
        info.className = "file-info bad";
        info.textContent = `${form.file.name}: ${fmtDur(d)}, terlalu panjang untuk engine ini (maksimal ${limit()} detik).`;
      } else {
        info.className = "file-info ok";
        info.textContent = `${form.file.name}: ${fmtDur(d)}, durasi sesuai.` + (d < 5 ? " Sampel di bawah 5 detik cenderung kurang mirip; 5–8 detik lebih baik." : "");
      }
    }

    function setFile(file) {
      form.file = file || null;
      form.duration = null;
      validateLocal();
      if (!file) return;
      const url = URL.createObjectURL(file);
      const probe = new Audio();
      probe.preload = "metadata";
      probe.onloadedmetadata = () => {
        form.duration = isFinite(probe.duration) ? probe.duration : null;
        URL.revokeObjectURL(url);
        validateLocal();
      };
      probe.onerror = () => {
        URL.revokeObjectURL(url);
        form.duration = null;
        info.className = "file-info bad";
        info.textContent = `${file.name}: browser tidak bisa membaca file ini. Pastikan formatnya WAV.`;
      };
      probe.src = url;
    }

    fileIn.addEventListener("change", () => setFile(fileIn.files[0]));
    engineSel.addEventListener("change", validateLocal);
    for (const ev of ["dragenter", "dragover"]) dz.addEventListener(ev, (e) => { e.preventDefault(); dz.dataset.over = "true"; });
    for (const ev of ["dragleave", "drop"]) dz.addEventListener(ev, (e) => { e.preventDefault(); dz.dataset.over = "false"; });
    dz.addEventListener("drop", (e) => {
      const f = e.dataTransfer.files[0];
      if (f) {
        const dt = new DataTransfer();
        dt.items.add(f);
        fileIn.files = dt.files;
        setFile(f);
      }
    });

    const formEl = h(
      "form",
      { class: "card", novalidate: true },
      h(
        "div",
        { class: "form-grid" },
        h("label", { class: "field", for: "v-name" }, "Nama profil", nameIn),
        h("label", { class: "field", for: "v-engine" }, "Engine", engineSel),
        h("label", { class: "field wide", for: "v-text" }, "Transkrip rekaman (harus persis)", textIn),
        h("div", { class: "field wide" }, "Rekaman referensi (WAV)", dz, info),
        h("label", { class: "field", for: "v-speed" }, "Kecepatan bawaan", speedIn),
        h("div", { class: "row", style: "justify-content:flex-end;align-self:end" }, submit),
      ),
    );
    formEl.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!nameIn.value.trim()) return toast("Isi nama profil.", "error");
      if (!textIn.value.trim()) return toast("Isi transkrip rekaman.", "error");
      if (!form.file) return toast("Pilih file WAV terlebih dahulu.", "error");
      const fd = new FormData();
      fd.append("name", nameIn.value.trim());
      fd.append("reference_text", textIn.value.trim());
      fd.append("engine_type", engineSel.value);
      fd.append("default_speed", speedIn.value || "1");
      fd.append("file", form.file);
      submit.disabled = true;
      submit.textContent = "Mengunggah…";
      const ok = await guarded(async () => {
        await api("/voices", { method: "POST", form: fd });
        return true;
      });
      submit.disabled = false;
      submit.textContent = "Simpan ke Voice Vault";
      if (ok) {
        toast("Suara tersimpan.", "ok");
        await route();
      }
    });

    const list = h("div", { class: "voice-list" });
    if (!S.voices.length) list.append(h("div", { class: "notice" }, "Belum ada suara. Unggah rekaman pertama Anda di atas."));
    else {
      const rows = S.voices.map((v) => {
        const del = h("button", { class: "btn small danger", type: "button" }, "Hapus");
        del.addEventListener("click", async () => {
          if (!(await confirmBox("Hapus suara ini?", `"${v.name}" akan dihapus dari Voice Vault.`, "Hapus", true))) return;
          const done = await guarded(async () => { await api(`/voices/${v.id}`, { method: "DELETE" }); return true; });
          if (done) { toast("Suara dihapus.", "ok"); await route(); }
        });
        return h(
          "tr",
          null,
          h("td", { class: "c-name" }, h("b", null, v.name), h("span", { class: "ref", title: v.reference_text }, "“", v.reference_text, "”")),
          h("td", null, h("span", { class: "badge accent" }, ({ gpt_sovits: "GPT-SoVITS", voxcpm: "VoxCPM2", openvoice: "OpenVoice" })[v.engine_type] || v.engine_type)),
          h("td", { class: "mono" }, v.duration_s ? fmtDur(v.duration_s) : "–"),
          h("td", { class: "mono" }, `${Number(v.default_speed).toFixed(2)}×`),
          h("td", null, h("audio", { controls: true, preload: "none", src: `${API}/voices/${encodeURIComponent(v.id)}/sample`, "aria-label": `Sampel suara ${v.name}` })),
          h("td", { class: "c-act" }, h("div", { class: "row" }, h("button", { class: "btn small", type: "button", onclick: () => editVoiceDialog(v) }, "Edit"), del)),
        );
      });
      list.append(
        h(
          "div",
          { class: "card table-card" },
          h("div", { class: "table-head" }, h("h2", null, "Suara tersimpan"), h("span", { class: "badge" }, `${S.voices.length} suara`)),
          h(
            "div",
            { class: "table-wrap" },
            h(
              "table",
              { class: "tbl" },
              h("thead", null, h("tr", null, ["Nama & transkrip", "Engine", "Durasi", "Kecepatan", "Sampel", ""].map((t) => h("th", { scope: "col" }, t)))),
              h("tbody", null, rows),
            ),
          ),
        ),
      );
    }

    $("#main").replaceChildren(
      h(
        "div",
        { class: "page" },
        h("div", { class: "page-head" }, h("div", null, h("h1", null, "Voice Vault"), h("p", null, "Rekaman referensi suara Anda. Hanya Anda yang memakainya; tidak ada suara pihak ketiga."))),
        h("div", { class: "notice warn", style: "margin-bottom:16px" }, h("span", null, h("b", null, "Tips kualitas: "), "rekam 5–8 detik di ruang tenang, satu kalimat utuh, lalu tulis transkrip persis. Rekaman terlalu singkat atau transkrip yang meleset membuat hasil kloning kurang mirip.")),
        formEl,
        list,
      ),
    );
  }

  // ------------------------------------------------------------------ edit voice
  async function editVoiceDialog(v) {
    const name = h("input", { type: "text", id: "ev-name", value: v.name, maxLength: 150 });
    const text = h("textarea", { id: "ev-text", rows: 3 });
    text.value = v.reference_text;
    const speed = h("input", { type: "number", id: "ev-speed", min: 0.75, max: 1.5, step: 0.05, value: v.default_speed });
    let saved = false;
    await modal({
      title: "Edit suara",
      body: h(
        "div",
        { class: "form-grid", style: "grid-template-columns:1fr" },
        h("label", { class: "field", for: "ev-name" }, "Nama profil", name),
        h("label", { class: "field", for: "ev-text" }, "Transkrip rekaman (harus persis)", text),
        h("label", { class: "field", for: "ev-speed" }, "Kecepatan bawaan", speed),
        h("p", { class: "hint" }, "Bila transkrip diubah, klik “Render ulang” pada blok yang sudah dirender agar memakai transkrip baru."),
      ),
      actions: [
        { label: "Batal", value: false },
        {
          label: "Simpan",
          kind: "primary",
          onClick: async () => {
            const r = await guarded(() => api(`/voices/${v.id}`, { method: "PATCH", json: { name: name.value, reference_text: text.value, default_speed: Number(speed.value) } }));
            if (!r) return "keep-open";
            saved = true;
          },
        },
      ],
    });
    if (saved) { toast("Suara diperbarui.", "ok"); await route(); }
  }

  // ------------------------------------------------------------------ new project
  async function newProjectDialog() {
    const title = h("input", { type: "text", id: "np-title", placeholder: "mis. Video Edukasi #1", maxLength: 255, autocomplete: "off" });
    const ratio = h("select", { id: "np-ratio" }, h("option", { value: "9:16" }, "9:16: Shorts / Reels / TikTok"), h("option", { value: "16:9" }, "16:9: YouTube"), h("option", { value: "1:1" }, "1:1: Persegi"));
    const voice = h("select", { id: "np-voice" }, h("option", { value: "" }, S.voices.length ? "Pilih nanti" : "Belum ada suara"), S.voices.map((v) => h("option", { value: v.id }, v.name)));
    if (S.voices.length) voice.value = S.voices[0].id;
    let createdId = null;
    await modal({
      title: "Proyek baru",
      body: h("div", { class: "form-grid", style: "grid-template-columns:1fr" }, h("label", { class: "field", for: "np-title" }, "Judul", title), h("label", { class: "field", for: "np-ratio" }, "Rasio layar", ratio), h("label", { class: "field", for: "np-voice" }, "Suara bawaan", voice)),
      actions: [
        { label: "Batal", value: false },
        {
          label: "Buat proyek",
          kind: "primary",
          onClick: async () => {
            if (!title.value.trim()) { toast("Isi judul proyek.", "error"); title.focus(); return "keep-open"; }
            const p = await guarded(() => api("/projects", { method: "POST", json: { title: title.value.trim(), aspect_ratio: ratio.value, default_voice_id: voice.value || null } }));
            if (!p) return "keep-open";
            createdId = p.id;
          },
        },
      ],
    });
    if (createdId) location.hash = `#/p/${createdId}`;
  }

  // ------------------------------------------------------------------ project
  async function loadProject(id) {
    S.project = await api(`/projects/${encodeURIComponent(id)}`);
    await refreshStatus();
  }

  async function refreshStatus() {
    if (!S.project) return null;
    const token = S.token;
    const st = await api(`/projects/${encodeURIComponent(S.project.id)}/synthesis-status`);
    if (token !== S.token) return null;
    S.status = new Map(st.blocks.map((b) => [b.block_id, b]));
    S.counts = { total: st.total, ready: st.ready, queued: st.queued, failed: st.failed, missing: st.missing };
    const now = Date.now();
    for (const b of st.blocks) {
      if (b.state === "queued") { if (!S.queuedSince.has(b.block_id)) S.queuedSince.set(b.block_id, now); }
      else S.queuedSince.delete(b.block_id);
    }
    paintAll();
    return st;
  }

  function stopPolling() {
    if (S.poll) clearTimeout(S.poll);
    S.poll = null;
  }

  function ensurePolling() {
    if (S.poll || !S.project) return;
    const token = S.token;
    const tick = async () => {
      S.poll = null;
      if (token !== S.token) return;
      try {
        await refreshStatus();
      } catch {
        /* jaringan sementara putus: coba lagi */
      }
      if (token === S.token && S.counts.queued > 0) S.poll = setTimeout(tick, 1000);
    };
    S.poll = setTimeout(tick, 700);
  }

  async function viewProject(id, token) {
    try {
      await loadProject(id);
    } catch (e) {
      if (token !== S.token) return;
      $("#main").replaceChildren(h("div", { class: "page" }, h("div", { class: "notice bad" }, e.status === 404 ? "Proyek tidak ditemukan." : e.message), h("p", null, h("a", { href: "#/" }, "← Kembali ke beranda"))));
      return;
    }
    if (token !== S.token) return;
    buildProjectPage();
    paintAll();
    if (S.counts.queued > 0) ensurePolling();
  }

  function voiceOptions(selected, inheritLabel) {
    const opts = [];
    if (inheritLabel) opts.push(h("option", { value: "" }, inheritLabel));
    else opts.push(h("option", { value: "" }, "Pilih suara…"));
    for (const v of S.voices) opts.push(h("option", { value: v.id, selected: v.id === selected }, v.name));
    return opts;
  }

  function buildProjectPage() {
    const p = S.project;
    const title = h("input", { class: "title-input", type: "text", value: p.title, maxLength: 255, "aria-label": "Judul proyek" });
    title.addEventListener("change", () => guarded(async () => {
      const v = title.value.trim();
      if (!v) { title.value = p.title; return toast("Judul tidak boleh kosong.", "error"); }
      S.project = { ...S.project, ...(await api(`/projects/${p.id}`, { method: "PATCH", json: { title: v } })), blocks: S.project.blocks };
      const row = S.projects.find((x) => x.id === p.id);
      if (row) row.title = v;
      paintSidebar(p.id);
    }));

    const voiceSel = h("select", { id: "p-voice", "aria-label": "Suara bawaan proyek" }, voiceOptions(p.default_voice_id));
    voiceSel.addEventListener("change", () => guarded(async () => {
      await api(`/projects/${p.id}`, { method: "PATCH", json: { default_voice_id: voiceSel.value || null } });
      toast("Suara proyek diperbarui. Blok yang suaranya berubah perlu dirender ulang.", "ok");
      await reloadProject();
    }));
    const seed = h("input", { type: "number", id: "p-seed", value: p.global_seed, "aria-label": "Seed", step: 1 });
    seed.addEventListener("change", () => guarded(async () => {
      const n = parseInt(seed.value, 10);
      if (!Number.isFinite(n)) { seed.value = S.project.global_seed; return; }
      await api(`/projects/${p.id}`, { method: "PATCH", json: { global_seed: n } });
      toast("Seed diperbarui. Semua blok perlu dirender ulang.", "ok");
      await reloadProject();
    }));

    const scriptArea = h("textarea", { id: "script", rows: 7, placeholder: "Tempel atau ketik naskah di sini. Pisahkan paragraf dengan baris kosong; tiap kalimat (. ? !) menjadi satu blok." });
    const scriptInfo = h("span", { class: "hint", id: "script-info" });
    const updateScriptInfo = () => {
      const t = scriptArea.value.trim();
      const sentences = t ? t.split(/(?<=[.!?])\s+/).filter((s) => s.trim()).length : 0;
      scriptInfo.textContent = t ? `${t.length} karakter · ±${sentences} blok` : "";
    };
    scriptArea.addEventListener("input", updateScriptInfo);
    const parseBtn = h("button", { class: "btn primary", type: "button", id: "parse-btn" }, "Pecah menjadi blok");
    const doParse = async () => {
      const raw = scriptArea.value;
      if (!raw.trim()) return toast("Tulis naskah terlebih dahulu.", "error");
      if (S.project.blocks.length && !(await confirmBox("Ganti seluruh naskah?", "Semua blok proyek ini akan diganti. Audio yang sudah dirender tetap tersimpan sebagai cache dan terpakai lagi bila kalimatnya sama.", "Ganti naskah", true))) return;
      parseBtn.disabled = true;
      const ok = await guarded(async () => { await api(`/projects/${p.id}/parse-script`, { method: "POST", json: { raw_script: raw } }); return true; });
      parseBtn.disabled = false;
      if (ok) { scriptArea.value = ""; updateScriptInfo(); await reloadProject(); document.getElementById("script-card").hidden = S.project.blocks.length > 0; }
    };
    parseBtn.addEventListener("click", doParse);
    scriptArea.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) doParse(); });
    const sampleBtn = h("button", { class: "btn ghost small", type: "button", onclick: () => { scriptArea.value = SAMPLE_SCRIPT; updateScriptInfo(); scriptArea.focus(); } }, "Isi contoh naskah");

    const scriptCard = h("section", { class: "card script-card", id: "script-card", hidden: p.blocks.length > 0, "aria-label": "Naskah" }, h("h2", { style: "font-size:17px;margin-bottom:12px" }, "Naskah"), scriptArea, h("div", { class: "script-foot" }, h("div", { class: "row" }, sampleBtn, scriptInfo), parseBtn));

    const toggleScript = h("button", { class: "btn small", type: "button", id: "toggle-script", onclick: () => { scriptCard.hidden = !scriptCard.hidden; if (!scriptCard.hidden) scriptArea.focus(); } }, "Ganti naskah");

    $("#main").replaceChildren(
      h(
        "div",
        { class: "page" },
        h(
          "div",
          { class: "proj-head" },
          title,
          h("div", { class: "proj-meta" }, h("label", { class: "field", for: "p-voice" }, "Suara bawaan", voiceSel), h("label", { class: "field", for: "p-seed" }, "Seed", seed), h("div", { class: "chips", id: "chips" })),
        ),
        h("div", { id: "banners" }),
        scriptCard,
        h("div", { class: "row", style: "justify-content:space-between;margin-top:18px", id: "blocks-head" }, h("h2", { style: "font-size:17px" }, "Blok narasi"), toggleScript),
        h("div", { class: "blocks", id: "blocks", role: "list" }),
        h(
          "div",
          { class: "actionbar" },
          h(
            "div",
            { class: "inner" },
            h("div", null, h("div", { class: "sum", id: "sum" }), h("div", { class: "progress", "aria-hidden": "true" }, h("i", { id: "bar", style: "width:0" }))),
            h("div", { class: "btns" }, h("button", { class: "btn", type: "button", id: "render-all" }, "Render semua"), h("button", { class: "btn primary", type: "button", id: "export-btn" }, "Ekspor master")),
          ),
        ),
      ),
    );
    $("#render-all").addEventListener("click", renderAll);
    $("#export-btn").addEventListener("click", exportDialog);
    buildBlocks();
  }

  async function reloadProject() {
    const id = S.project.id;
    const token = S.token;
    S.project = await api(`/projects/${encodeURIComponent(id)}`);
    if (token !== S.token) return;
    const row = S.projects.find((x) => x.id === id);
    if (row) row.block_count = S.project.blocks.length;
    paintSidebar(id);
    buildProjectPage();
    await refreshStatus();
    if (S.counts.queued > 0) ensurePolling();
  }

  // ---- blocks
  function buildBlocks() {
    const list = $("#blocks");
    list.replaceChildren();
    const blocks = S.project.blocks;
    if (!blocks.length) {
      list.append(h("div", { class: "notice" }, "Belum ada blok. Tempel naskah di atas lalu klik “Pecah menjadi blok”."));
      return;
    }
    blocks.forEach((b, i) => list.append(buildBlock(b, i)));
  }

  function autoGrow(ta) {
    ta.style.height = "auto";
    ta.style.height = ta.scrollHeight + 2 + "px";
  }

  function buildBlock(b, index) {
    const ta = h("textarea", { class: "text", rows: 1, value: b.raw_text, "aria-label": `Teks blok ${index + 1}`, spellcheck: false });
    const spoken = h("p", { class: "spoken" });
    const speed = h("input", { type: "range", min: 0.75, max: 1.5, step: 0.05, value: b.speech_speed, "aria-label": `Kecepatan blok ${index + 1}` });
    const speedVal = h("span", { class: "val" }, `${Number(b.speech_speed).toFixed(2)}×`);
    const pause = h("input", { type: "number", min: 0, max: 10000, step: 50, value: b.pause_after_ms, "aria-label": `Jeda setelah blok ${index + 1} (ms)` });
    const voice = h("select", { "aria-label": `Suara blok ${index + 1}` }, voiceOptions(b.voice_profile_id, "Ikuti proyek"));
    const stateBox = h("div", { class: "state" });
    const audioBox = h("div", { style: "display:contents" });
    const renderBtn = h("button", { class: "btn small", type: "button" }, "Render");
    const tools = h(
      "div",
      { class: "block-tools" },
      h("button", { class: "btn ghost small", type: "button", title: "Pisahkan blok di posisi kursor", onclick: () => splitBlock(b.id, ta) }, "Pisah"),
      h("button", { class: "btn ghost small", type: "button", title: "Gabungkan dengan blok berikutnya", disabled: index === S.project.blocks.length - 1, onclick: () => mergeNext(b.id, index) }, "Gabung ↓"),
      h("button", { class: "btn ghost small danger", type: "button", title: "Hapus blok", onclick: () => deleteBlock(b.id, index) }, "Hapus"),
    );

    const card = h(
      "article",
      { class: "block", role: "listitem", dataset: { id: b.id, state: "missing" } },
      h("div", { class: "gutter" }, h("span", { class: "num" }, String(index + 1)), h("span", { class: "dot", "aria-hidden": "true" })),
      h(
        "div",
        { class: "body" },
        ta,
        spoken,
        h("div", { class: "controls" }, h("div", { class: "ctl" }, h("div", { class: "ctl-head" }, "Kecepatan", speedVal), speed), h("label", { class: "ctl" }, "Jeda (ms)", pause), h("label", { class: "ctl" }, "Suara", voice)),
        h("div", { class: "audio-row" }, stateBox, audioBox, renderBtn, tools),
      ),
    );
    card._refs = { ta, spoken, speed, speedVal, pause, voice, stateBox, audioBox, renderBtn };

    // --- perilaku
    const block = () => S.project.blocks.find((x) => x.id === b.id);
    const save = (patch) => guarded(async () => {
      const upd = await api(`/blocks/${b.id}`, { method: "PATCH", json: patch });
      const i = S.project.blocks.findIndex((x) => x.id === b.id);
      if (i >= 0) S.project.blocks[i] = upd;
      paintBlockText(card, upd);
      await refreshStatus();
    });
    ta.addEventListener("input", () => autoGrow(ta));
    ta.addEventListener("change", () => {
      const v = ta.value.trim();
      if (!v) { ta.value = block().raw_text; autoGrow(ta); return toast("Teks blok tidak boleh kosong. Gunakan “Hapus” untuk membuang blok.", "error"); }
      if (v !== block().raw_text) save({ raw_text: v });
    });
    let t = null;
    speed.addEventListener("input", () => { speedVal.textContent = `${Number(speed.value).toFixed(2)}×`; clearTimeout(t); t = setTimeout(() => save({ speech_speed: Number(speed.value) }), 350); });
    pause.addEventListener("change", () => { const n = clamp(parseInt(pause.value, 10) || 0, 0, 10000); pause.value = n; save({ pause_after_ms: n }); });
    voice.addEventListener("change", () => save({ voice_profile_id: voice.value || null }));
    renderBtn.addEventListener("click", () => renderBlock(b.id));

    paintBlockText(card, b);
    requestAnimationFrame(() => autoGrow(ta));
    return card;
  }

  function paintBlockText(card, b) {
    const r = card._refs;
    if (r.ta.value !== b.raw_text) r.ta.value = b.raw_text;
    autoGrow(r.ta);
    const differs = b.normalized_text && b.normalized_text !== b.raw_text;
    r.spoken.hidden = !differs;
    r.spoken.replaceChildren(h("b", null, "Dibaca: "), b.normalized_text);
    r.speed.value = b.speech_speed;
    r.speedVal.textContent = `${Number(b.speech_speed).toFixed(2)}×`;
    r.pause.value = b.pause_after_ms;
    r.voice.value = b.voice_profile_id || "";
  }

  function hasVoiceFor(b) {
    return Boolean(b.voice_profile_id || S.project.default_voice_id);
  }

  function paintBlockState(card) {
    const id = card.dataset.id;
    const b = S.project.blocks.find((x) => x.id === id);
    if (!b) return;
    const st = S.status.get(id) || { state: "missing" };
    const r = card._refs;
    card.dataset.state = st.state;
    r.stateBox.replaceChildren();
    r.renderBtn.className = "btn small";
    r.renderBtn.disabled = false;
    r.renderBtn.textContent = "Render";
    r.renderBtn.title = "";

    if (st.state === "ready") {
      if (r.audioBox.dataset.asset !== st.asset_id) {
        r.audioBox.dataset.asset = st.asset_id;
        r.audioBox.replaceChildren(h("audio", { controls: true, preload: "none", src: assetUrl(st.asset_id), "aria-label": `Audio blok ${S.project.blocks.indexOf(b) + 1}` }));
      }
      setKids(r.stateBox, h("span", { class: "badge ok" }, "Siap"), st.duration_ms ? h("span", { class: "mono muted" }, fmtSec(st.duration_ms)) : null);
      r.renderBtn.textContent = "Render ulang";
      r.renderBtn.className = "btn ghost small";
      r.renderBtn.title = "Buat ulang audio blok ini (hasil bisa sedikit berbeda)";
    } else {
      r.audioBox.replaceChildren();
      delete r.audioBox.dataset.asset;
      if (st.state === "queued") {
        r.stateBox.replaceChildren(h("span", { class: "spinner", "aria-hidden": "true" }), h("span", null, "Merender…"));
        r.renderBtn.disabled = true;
      } else if (st.state === "failed") {
        r.stateBox.replaceChildren(h("span", { class: "err" }, `Gagal: ${st.error || "tidak diketahui"}`));
        r.renderBtn.textContent = "Coba lagi";
        r.renderBtn.className = "btn small primary";
      } else {
        r.stateBox.replaceChildren(h("span", { class: "badge" }, "Perlu render"));
        r.renderBtn.className = "btn small primary";
        if (!hasVoiceFor(b)) {
          r.renderBtn.disabled = true;
          r.renderBtn.title = "Pilih suara untuk proyek atau blok ini terlebih dahulu";
        }
      }
    }
  }

  function paintAll() {
    if (!S.project || !$("#blocks")) return;
    document.querySelectorAll("#blocks .block").forEach(paintBlockState);
    const c = S.counts;
    const chips = $("#chips");
    if (chips) {
      setKids(chips,
        h("span", { class: "badge ok" }, `${c.ready} siap`),
        c.queued ? h("span", { class: "badge info" }, `${c.queued} antre`) : null,
        c.failed ? h("span", { class: "badge bad" }, `${c.failed} gagal`) : null,
        c.missing ? h("span", { class: "badge" }, `${c.missing} perlu render`) : null,
      );
    }
    const needs = c.missing + c.failed;
    const sum = $("#sum");
    if (sum) {
      setKids(sum,
        c.total === 0 ? "Belum ada blok." : c.queued ? h("span", null, h("b", null, `${c.queued} blok`), " sedang dirender…") : needs === 0 ? h("span", null, h("b", null, "Semua blok siap."), " Anda bisa mengekspor master.") : h("span", null, h("b", null, `${needs} blok`), " perlu dirender sebelum ekspor."),
      );
      $("#bar").style.width = c.total ? `${Math.round((c.ready / c.total) * 100)}%` : "0";
    }
    const ra = $("#render-all");
    if (ra) {
      ra.disabled = c.total === 0 || c.queued > 0 || needs === 0 || !S.project.default_voice_id && S.project.blocks.some((b) => !b.voice_profile_id);
      ra.textContent = needs > 0 ? `Render ${needs} blok` : "Render semua";
    }
    const ex = $("#export-btn");
    if (ex) {
      ex.disabled = c.total === 0 || c.ready !== c.total;
      ex.title = ex.disabled ? "Semua blok harus sudah dirender" : "";
    }
    paintBanners();
  }

  function paintBanners() {
    const box = $("#banners");
    if (!box) return;
    box.replaceChildren();
    const p = S.project;
    const anyNoVoice = p.blocks.some((b) => !b.voice_profile_id) && !p.default_voice_id;
    if (!S.voices.length && p.blocks.length) {
      box.append(h("div", { class: "notice warn", style: "margin-bottom:14px" }, h("span", null, h("b", null, "Belum ada suara. "), h("a", { href: "#/voices" }, "Tambahkan di Voice Vault"), " lalu pilih sebagai suara bawaan proyek.")));
    } else if (anyNoVoice && p.blocks.length) {
      box.append(h("div", { class: "notice warn", style: "margin-bottom:14px" }, h("span", null, h("b", null, "Pilih suara bawaan "), "di kolom “Suara bawaan” di atas untuk mulai merender.")));
    }
    if (S.worker.online && S.worker.backend === "mock" && p.blocks.length) {
      box.append(h("div", { class: "notice warn", style: "margin-bottom:14px" }, h("span", null, h("b", null, "Mode uji: "), "worker memakai suara uji, jadi hasil render hanya berupa nada “bip”, bukan suara Anda. Suara asli butuh engine VoxCPM2 di mesin GPU (lihat README worker).")));
    }
    if (S.worker.online === false && p.blocks.length) {
      box.append(h("div", { class: "notice bad", style: "margin-bottom:14px" }, h("span", null, h("b", null, "Worker TTS tidak aktif. "), "Render tidak akan diproses. Jalankan scripts/dev.sh.")));
    }
    const stuck = [...S.queuedSince.values()].some((t) => Date.now() - t > 20000);
    if (stuck && S.counts.queued > 0) {
      box.append(h("div", { class: "notice bad", style: "margin-bottom:14px" }, h("span", null, h("b", null, "Belum ada worker yang mengambil job. "), "Pastikan Redis dan worker TTS sedang berjalan.")));
    }
  }

  // ---- aksi blok
  async function renderBlock(blockId) {
    const card = document.querySelector(`.block[data-id="${CSS.escape(blockId)}"]`);
    const st = S.status.get(blockId);
    const r = await guarded(() => api(`/blocks/${blockId}/synthesize-audio${st && st.state === "ready" ? "?force=true" : ""}`, { method: "POST" }));
    if (!r) return;
    if (r.status === "cached") toast("Audio diambil dari cache.", "ok");
    await refreshStatus();
    ensurePolling();
    if (card) card.classList.remove("flash");
  }

  async function renderAll() {
    const r = await guarded(() => api(`/projects/${S.project.id}/synthesize-all`, { method: "POST" }));
    if (!r) return;
    const parts = [];
    if (r.cached) parts.push(`${r.cached} dari cache`);
    if (r.queued) parts.push(`${r.queued} dirender`);
    if (r.in_progress) parts.push(`${r.in_progress} sudah berjalan`);
    toast(parts.length ? parts.join(", ") + "." : "Tidak ada yang perlu dirender.", "ok");
    await refreshStatus();
    ensurePolling();
  }

  async function splitBlock(blockId, ta) {
    const pos = ta.selectionStart;
    const text = ta.value;
    if (ta.selectionStart !== ta.selectionEnd || pos < 1 || pos >= text.trimEnd().length) {
      return toast("Klik di dalam teks, tepat di tempat blok ingin dipisah, lalu tekan “Pisah”.", "error");
    }
    const ok = await guarded(async () => {
      const cur = S.project.blocks.find((x) => x.id === blockId);
      if (text.trim() !== cur.raw_text) await api(`/blocks/${blockId}`, { method: "PATCH", json: { raw_text: text } }); // simpan dulu agar posisi sesuai
      await api(`/blocks/${blockId}/split`, { method: "POST", json: { position: pos } });
      return true;
    });
    if (ok) await reloadProject();
  }

  async function mergeNext(blockId, index) {
    const next = S.project.blocks[index + 1];
    if (!next) return;
    const ok = await guarded(async () => { await api("/blocks/merge", { method: "POST", json: { block_ids: [blockId, next.id] } }); return true; });
    if (ok) await reloadProject();
  }

  async function deleteBlock(blockId, index) {
    if (!(await confirmBox("Hapus blok ini?", `Blok ${index + 1} akan dihapus dari naskah.`, "Hapus", true))) return;
    const ok = await guarded(async () => { await api(`/blocks/${blockId}`, { method: "DELETE" }); return true; });
    if (ok) await reloadProject();
  }

  // ---- ekspor
  async function exportDialog() {
    const wav = h("input", { type: "checkbox", checked: true, id: "x-wav" });
    const mp3 = h("input", { type: "checkbox", checked: true, id: "x-mp3" });
    const fade = h("input", { type: "number", id: "x-fade", min: 0, max: 50, step: 1, value: 15 });
    const result = h("div", { class: "result" });
    const body = h(
      "div",
      { class: "result" },
      h("div", { class: "checks" }, h("label", { class: "check", for: "x-wav" }, wav, "WAV 24-bit"), h("label", { class: "check", for: "x-mp3" }, mp3, "MP3 320 kbps")),
      h("label", { class: "field", for: "x-fade" }, "Fade antar-blok (ms), meredam bunyi klik", fade),
      h("p", { class: "hint" }, "Mastering otomatis: high-pass 80 Hz, noise gate, compressor 3:1, normalisasi −14 LUFS, true peak ≤ −1 dBTP. Takarir .srt selalu disertakan."),
      result,
    );
    await modal({
      title: "Ekspor master",
      body,
      actions: [
        { label: "Tutup", value: false },
        {
          label: "Mulai ekspor",
          kind: "primary",
          onClick: async ({ btn }) => {
            const formats = [wav.checked && "wav", mp3.checked && "mp3"].filter(Boolean);
            if (!formats.length) { toast("Pilih minimal satu format audio.", "error"); return "keep-open"; }
            btn.textContent = "Memproses…";
            result.replaceChildren(h("div", { class: "row muted" }, h("span", { class: "spinner" }), "Mastering sedang berjalan, mohon tunggu…"));
            try {
              const res = await api(`/projects/${S.project.id}/export-master`, { method: "POST", json: { formats, crossfade_ms: clamp(parseInt(fade.value, 10) || 0, 0, 50) } });
              result.replaceChildren(exportResult(res));
            } catch (e) {
              result.replaceChildren(h("div", { class: "notice bad" }, e.message));
              if (e.status === 409 && e.data && e.data.missing_block_ids) { await refreshStatus(); }
            }
            btn.textContent = "Ekspor lagi";
            return "keep-open";
          },
        },
      ],
    });
  }

  function exportResult(res) {
    const lufsOk = res.lufs !== null && Math.abs(res.lufs + 14) <= 0.5;
    const tpOk = res.true_peak_db !== null && res.true_peak_db <= -1;
    return h(
      "div",
      { class: "result" },
      h("div", { class: "notice", style: "color:#bfead3;border-color:rgba(76,195,138,.5)" }, "Ekspor selesai."),
      h("div", { class: "metrics" }, h("div", { class: "metric" }, h("small", null, "Loudness"), h("b", null, res.lufs === null ? "-" : `${res.lufs.toFixed(1)} LUFS`), h("small", { style: "color:" + (lufsOk ? "var(--ok)" : "var(--bad)") }, lufsOk ? "target −14 ✓" : "di luar target")), h("div", { class: "metric" }, h("small", null, "True peak"), h("b", null, res.true_peak_db === null ? "-" : `${res.true_peak_db.toFixed(1)} dBTP`), h("small", { style: "color:" + (tpOk ? "var(--ok)" : "var(--bad)") }, tpOk ? "≤ −1 ✓" : "terlalu tinggi")), h("div", { class: "metric" }, h("small", null, "Durasi"), h("b", null, fmtSec(res.duration_ms)))),
      h(
        "div",
        { class: "dl" },
        res.assets.map((a) => {
          const url = assetUrl(a.id);
          return h("div", { class: "file" }, h("span", { class: "fname", title: a.filename }, a.filename), h("a", { class: "btn small", href: url, download: a.filename }, `Unduh .${a.format}`), a.format !== "srt" ? h("audio", { controls: true, preload: "none", src: url }) : null);
        }),
      ),
    );
  }

  // ------------------------------------------------------------------ boot
  window.addEventListener("hashchange", route);
  buildShell();
  checkHealth();
  checkWorker();
  setInterval(checkHealth, 20000);
  setInterval(checkWorker, 10000);
  route();
})();
