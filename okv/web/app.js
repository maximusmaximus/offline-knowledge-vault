/* Offline Knowledge Vault — Dual-Mode Cross-Browser UI (ES2020, Zero External Dependencies) */
(function () {
  "use strict";

  const RUNTIME_IDS = ["kiwix-tools", "kiwix-tools-windows", "llama-cpp-linux", "llama-cpp-windows"];
  const MACOS_RUNTIME_IDS = [
    "kiwix-tools-macos",
    "llama-cpp-macos-arm64",
    "llama-cpp-macos-x64",
    "pmtiles-cli-macos-arm64",
    "pmtiles-cli-macos-x64",
  ];
  const FAT32_MAX = 4 * 1024 * 1024 * 1024 - 1;
  const BUNDLE_OVERHEAD = 8 * 1024 * 1024;
  const AI_MODELS = [
    { id: "llm-gemma4-26b-a4b-gguf", bytes: 16947541728, label: "Gemma 4 26B-A4B MoE (16.95 GB)" },
    { id: "llm-qwen35-27b-gguf", bytes: 16740812704, label: "Qwen 3.5 27B (16.74 GB)" },
    { id: "llm-gpt-oss-20b-gguf", bytes: 11624759488, label: "gpt-oss 20B MoE (11.62 GB)" },
    { id: "llm-gemma4-12b-gguf", bytes: 7121861440, label: "Gemma 4 12B IT (7.12 GB)" },
    { id: "llm-qwen35-9b-gguf", bytes: 5680522464, label: "Qwen 3.5 9B (5.68 GB)" },
    { id: "llm-gemma4-e4b-gguf", bytes: 4977171584, label: "Gemma 4 E4B IT (4.98 GB)" },
    { id: "llm-gemma4-e2b-gguf", bytes: 3106738272, label: "Gemma 4 E2B (3.11 GB)" },
    { id: "llm-qwen35-4b-gguf", bytes: 2740937888, label: "Qwen 3.5 4B (2.74 GB)" },
    { id: "llm-qwen35-2b-gguf", bytes: 1280835840, label: "Qwen 3.5 2B (1.28 GB)" },
    { id: "llm-qwen35-0.8b-gguf", bytes: 532517120, label: "Qwen 3.5 0.8B (533 MB)" },
    { id: "llm-smollm2-360m-gguf", bytes: 270590880, label: "SmolLM2 360M (271 MB)" },
    { id: "llm-gemma3-270m-gguf", bytes: 253115424, label: "Gemma 3 270M (253 MB)" },
  ];

  const S = {
    appMode: false,
    boot: null,
    allItems: [],
    filteredItems: [],
    selectedIds: new Set(),
    activeTab: "search",
    searchTimer: null,
    sse: null,
    // Wizard state
    wizStep: 1,
    wizDrives: [],
    wizSelectedDrive: null,
    wizDest: "",
    wizKit: 2,
    wizIds: new Set(),
    wizFit: null,
    wizJobId: null,
    wizPollTimer: null,
    // Live Transfer Monitor state (auto-attached across reload & tabs)
    activeJobId: null,
    activeJob: null,
    txFilter: "all",
    txSearch: "",
    txPollTimer: null,
    txLastTableRender: 0,
    // AI chat & custom skills
    chatHistory: [],
    aiProfiles: [],
    aiActiveProfile: "llm-gemma3-270m-gguf",
    aiSkillsPack: null,
    aiPinnedSkills: new Set(),
    // Links modal cache
    linksItems: [],
    // Latest drive reconnect alert
    lastAlert: null,
    // Connected-Drive Machine Setup & Error Debugger state
    onbData: null,
    onbSelectedDeps: new Set(),
    onbSelectedApps: new Set(),
    onbSelectedAgent: "coordinator",
    onbLastRun: null,
  };

  const $ = (id) => document.getElementById(id);
  const esc = (s) =>
    String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  function humanBytes(n) {
    if (n == null || isNaN(n)) return "?";
    let v = Number(n);
    const units = ["B", "KB", "MB", "GB", "TB"];
    for (let i = 0; i < units.length; i++) {
      if (Math.abs(v) < 1000 || i === units.length - 1) {
        if (i === 0) return `${Math.round(v)} B`;
        if (i >= 4) return `${v.toFixed(2)} ${units[i]}`;
        return `${v.toFixed(v >= 100 ? 1 : v >= 10 ? 1 : 2)} ${units[i]}`;
      }
      v /= 1000;
    }
    return `${v.toFixed(2)} TB`;
  }

  function formatEta(sec) {
    if (sec == null || !isFinite(sec) || sec < 0) return "—";
    if (sec < 60) return `${Math.round(sec)}s`;
    if (sec < 3600) return `${Math.floor(sec / 60)}m ${Math.round(sec % 60)}s`;
    return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m`;
  }

  function tierLabel(t) {
    return t < 1000 ? `${t}G` : `${Math.round(t / 1000)}T`;
  }

  function toast(msg, kind = "") {
    const stack = $("toastStack");
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.25s";
      setTimeout(() => el.remove(), 260);
    }, 4500);
  }

  async function apiGet(path) {
    const r = await fetch(path, { cache: "no-store" });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
    return data;
  }

  async function apiPost(path, body = {}) {
    const hdrs = { "Content-Type": "application/json" };
    const csrf = (typeof sessionStorage !== "undefined" && sessionStorage.getItem("okv_csrf")) || (S.boot && S.boot.principal && S.boot.principal.csrf_token) || "";
    if (csrf) hdrs["X-OKV-CSRF"] = csrf;
    const r = await fetch(path, {
      method: "POST",
      headers: hdrs,
      body: JSON.stringify(body),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
    return data;
  }

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      URL.revokeObjectURL(url);
      a.remove();
    }, 800);
  }

  function playChime() {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const ctx = new Ctx();
      [523.25, 659.25, 783.99].forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.08, ctx.currentTime + idx * 0.12);
        gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + idx * 0.12 + 0.35);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(ctx.currentTime + idx * 0.12);
        osc.stop(ctx.currentTime + idx * 0.12 + 0.36);
      });
    } catch (_) {}
  }

  function sendWebNotification(title, body) {
    try {
      if ("Notification" in window && Notification.permission === "granted") {
        new Notification(title, { body });
      }
    } catch (_) {}
  }

  // -------------------- Initialization --------------------

  async function init() {
    initTheme();
    bindEvents();

    // Detect if backed by live local OKV server vs static browser fallback (GitHub Pages or file://)
    let boot = null;
    if (window.location.protocol.startsWith("http")) {
      try {
        const r = await fetch("/api/bootstrap", { cache: "no-store" });
        if (r.ok && (r.headers.get("content-type") || "").includes("application/json")) {
          const parsed = await r.json();
          if (parsed && parsed.app_mode === true) boot = parsed;
        }
      } catch (_) {}
    }

    if (boot) {
      S.appMode = true;
      S.boot = boot;
      const res = await apiGet("/api/search?limit=1000");
      S.allItems = res.items || [];
      setupAppModeUI();
      connectSSE();
      attachLatestTransfer();
    } else {
      S.appMode = false;
      let staticData = window.OKV_STATIC_DATA;
      if (!staticData && window.location.protocol.startsWith("http")) {
        try {
          const r = await fetch("data/catalog.json");
          if (r.ok) staticData = await r.json();
        } catch (_) {}
      }
      if (!staticData) {
        $("resultsSummary").textContent = "Could not load vault-data.js. Run `okv build-site` or `okv serve`.";
        return;
      }
      S.boot = staticData;
      S.allItems = staticData.items || [];
      setupFallbackModeUI();
    }

    populateFilters();
    renderOverview();
    refreshGapsData();
    refreshTorrentsData();
    refreshNetworkData();
    renderSearchKpis();
    renderCategories();
    renderCadenceView();
    if (!S.appMode && S.boot.ai_profiles) populateAiProfiles(S.boot.ai_profiles);
    await runSearch();

    // Update header & footer metadata
    const relUrl = S.boot.releases_url || "https://github.com/maximusmaximus/offline-knowledge-vault/releases/latest";
    $("lnkDlWin").href = relUrl;
    if ($("lnkDlMac")) $("lnkDlMac").href = relUrl;
    $("lnkDlLinux").href = relUrl;
    if ($("lnkDlAndroid")) $("lnkDlAndroid").href = `${relUrl.replace(/\/$/, "")}/download/okv-android-universal.apk`;
    $("repoLink").href = S.boot.repo_url || "https://github.com/maximusmaximus/offline-knowledge-vault";
    const checked = S.boot.checked_at ? `Verified ${S.boot.checked_at.slice(0, 10)}` : "";
    $("brandSub").textContent = `v${S.boot.version || "2.0.0"} · ${S.allItems.length} sources${checked ? " · " + checked : ""}`;
    $("footerRight").textContent = S.appMode
      ? `Running locally (${S.boot.platform})${S.boot.lan_ip ? " · LAN: http://" + S.boot.lan_ip + ":" + window.location.port : ""}`
      : S.boot.is_drive_bundle
      ? "Offline Portable Drive — Browser Fallback Mode"
      : "GitHub Pages Live Freshness & Fallback Catalog";

    // Route from hash, or open clean Overview on GitHub Pages / First-Run Wizard in local app
    const hash = window.location.hash.replace("#", "");
    if (["overview", "search", "categories", "cadence", "wizard", "onboarding", "drives", "ai", "visual"].includes(hash)) {
      switchTab(hash);
    } else if (S.appMode && S.boot.first_run) {
      $("tabBadgeWizard").style.display = "inline";
      $("btnSkipWizard").style.display = "inline-flex";
      switchTab("wizard");
    } else if (!S.appMode) {
      switchTab("overview");
    }
    if (S.appMode && S.activeTab !== "onboarding") checkOnboardingBadge();
  }

  function setupAppModeUI() {
    const pill = $("modePill");
    pill.className = "mode-pill app";
    updateDbModePill();
    $("searchModeSelect").style.display = "inline-block";
    $("searchModeSelect").value = (S.boot.config && S.boot.config.search_mode) || "auto";
    $("wrapLocalOnly").style.display = "inline-flex";
    $("btnDbQuick").style.display = "inline-flex";
    $("btnLiveSyncCatalog").style.display = "inline-flex";
    $("drivesAppContent").style.display = "block";
    $("drivesFallbackBox").style.display = "none";
    $("upgradeBanner").style.display = "none";
    $("btnGetApp").style.display = "none";

    // Browser selector
    const browsers = S.boot.browsers || [];
    if (browsers.length > 1) {
      const sel = $("browserSelect");
      sel.innerHTML = browsers.map((b) => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join("");
      sel.value = (S.boot.config && S.boot.config.preferred_browser) || "default";
      sel.style.display = "inline-block";
      $("btnOpenBrowser").style.display = "inline-flex";
    }

    $("chkAutoPlugin").checked = !(S.boot.config && S.boot.config.auto_update_on_plugin === false);
    refreshAiStatus();
  }

  function updateDbModePill() {
    if (!S.appMode) return;
    const installed = S.boot && S.boot.db_installed;
    $("modePillText").textContent = installed ? "APP · SQLite FTS5" : "APP · Direct Search";
    $("btnDbQuick").textContent = installed ? "Rebuild DB" : "Install DB";
    $("btnDbQuick").title = installed
      ? "Rebuild SQLite FTS5 vault.db with latest catalog & local documents"
      : "Install vault.db for ranked Porter-stemmed FTS5 search, relations & local doc indexing";
  }

  function setupFallbackModeUI() {
    const pill = $("modePill");
    pill.className = "mode-pill fallback";
    $("modePillText").textContent = S.boot.is_drive_bundle ? "USB FALLBACK" : "LIVE CATALOG";
    pill.addEventListener("click", () => openModal("upgradeModal"));
    $("btnGetApp").style.display = "inline-flex";
    $("wizardFallbackNotice").style.display = "block";
    $("wizSimWrap").style.display = "block";
    $("wizFallbackCmdBox").style.display = "block";
    $("btnWizStageOnly").style.display = "none";
    $("btnWizDryRun").style.display = "none";
    $("btnWizStart").textContent = "Copy CLI Command";
    $("drivesFallbackBox").style.display = "block";
    $("drivesAppContent").style.display = "none";
    $("aiControlsRow").style.display = "none";
    $("aiStatusBox").innerHTML =
      `Running in <strong>Browser Fallback Mode</strong>. Chat uses instant client-side catalog retrieval. ` +
      `<a href="#" id="lnkAiUpgrade">Install the desktop app</a> for local <code>llama.cpp</code> GGUF inference.`;
    setTimeout(() => {
      const l = $("lnkAiUpgrade");
      if (l) l.addEventListener("click", (e) => { e.preventDefault(); openModal("upgradeModal"); });
    }, 0);
  }

  function connectSSE() {
    if (!S.appMode || typeof EventSource === "undefined") return;
    try {
      S.sse = new EventSource("/api/events");
      S.sse.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "transfer_progress" || msg.type === "transfer_complete" || msg.type === "transfer_failed" || msg.type === "transfer_cancelled") {
            if (msg.job) {
              if (!S.activeJobId || S.activeJobId === msg.job.id || msg.job.status === "running") {
                S.activeJobId = msg.job.id;
                S.activeJob = msg.job;
                renderLiveTransferMonitor(msg.job, msg.type !== "transfer_progress");
                ensureTransferPolling(msg.job.status === "running");
              }
              if (msg.job.id === S.wizJobId) {
                renderTransferProgress(msg.job);
              }
            }
            if (msg.type === "transfer_complete") {
              playChime();
              sendWebNotification("Offline Knowledge Vault Ready", `Transfer complete to ${msg.job.dest}`);
              toast(`Transfer complete! Drive ${msg.job.dest} is ready for Windows, macOS & Linux.`, "ok");
              refreshBootstrapPartial();
              if (S.activeTab === "drives") refreshDrivesView();
            } else if (msg.type === "transfer_cancelled" || msg.type === "transfer_failed") {
              if (S.activeTab === "drives") refreshDrivesView();
            }
          } else if (msg.type === "vault_connected") {
            S.lastAlert = msg;
            const sp = msg.sync_plan;
            const c = sp ? sp.counts : null;
            const totalAct = c ? c.total_actions : ((msg.updates && msg.updates.updates_count) || 0);
            const strip = $("alertStrip");
            if (totalAct > 0) {
              const parts = [];
              if (c && c.repairs) parts.push(`${c.repairs} missing repair(s)`);
              if (c && c.updates) parts.push(`${c.updates} update(s)`);
              if (c && (c.model_upgrades + c.runtimes)) parts.push(`${c.model_upgrades + c.runtimes} AI/runtime upgrade(s)`);
              if (c && c.new_items) parts.push(`${c.new_items} new repo item(s)`);
              const summary = parts.length ? parts.join(", ") : `${totalAct} update(s)`;
              const sizeTxt = sp ? sp.total_download_human : (msg.updates && msg.updates.total_update_human) || "";
              $("alertStripText").innerHTML = `<strong>Vault Drive Connected:</strong> ${esc(msg.drive_name)} — <strong>${esc(summary)}</strong> (${esc(sizeTxt)}) ready to sync.`;
              $("btnAlertAction").textContent = "View & Sync";
              $("btnAlertAction").dataset.alertTarget = "drives";
              $("tabBadgeUpdates").textContent = String(totalAct);
              $("tabBadgeUpdates").style.display = "inline";
              toast(`Vault drive ${msg.drive_name} connected: ${summary}`, "warn");
              sendWebNotification("OKV Drive Reconnected", `${msg.drive_name}: ${summary}`);
            } else {
              $("alertStripText").innerHTML = `<strong>Vault Drive Connected:</strong> ${esc(msg.drive_name)} — all items are verified and up to date! Open <strong>Machine Setup</strong> to check dependencies &amp; start an agent.`;
              $("btnAlertAction").textContent = "Machine Setup →";
              $("btnAlertAction").dataset.alertTarget = "onboarding";
              toast(`Vault drive ${msg.drive_name} connected (up to date)`, "ok");
            }
            strip.classList.add("show");
            checkOnboardingBadge();
          } else if (msg.type === "blank_drive_connected") {
            S.lastAlert = msg;
            const drv = msg.drive || {};
            const strip = $("alertStrip");
            $("alertStripText").innerHTML =
              `<strong>New Drive Detected:</strong> ${esc(drv.name || drv.path)} (${esc(drv.free_human || "")} free, ${esc(drv.filesystem || "")}) — no OKV vault found. Open the Setup Wizard to configure it (nothing written automatically).`;
            $("btnAlertAction").textContent = "Set Up This Drive →";
            $("btnAlertAction").dataset.alertTarget = "wizard";
            $("btnAlertAction").dataset.blankDrivePath = drv.suggested_vault_path || drv.path || "";
            strip.classList.add("show");
            toast(`New blank drive ${drv.name || drv.path} detected — open Setup Wizard to configure`, "ok");
          } else if (msg.type === "auto_update_started") {
            S.wizJobId = msg.job_id;
            S.activeJobId = msg.job_id;
            toast(`Auto-syncing ${msg.summary || (msg.count + " item(s)")} on ${msg.vault_path}…`, "ok");
            attachLatestTransfer();
            refreshDrivesView();
          }
        } catch (_) {}
      };
    } catch (_) {}
  }

  async function refreshBootstrapPartial() {
    if (!S.appMode) return;
    try {
      S.boot = await apiGet("/api/bootstrap");
      updateDbModePill();
    } catch (_) {}
  }

  // -------------------- Theme & Tabs --------------------

  function initTheme() {
    const saved = localStorage.getItem("okv_theme") || "dark";
    document.documentElement.setAttribute("data-theme", saved);
    $("btnTheme").textContent = saved === "dark" ? "☀ Light" : "☾ Dark";
  }

  function toggleTheme() {
    const cur = document.documentElement.getAttribute("data-theme") || "dark";
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("okv_theme", next);
    $("btnTheme").textContent = next === "dark" ? "☀ Light" : "☾ Dark";
  }

  function switchTab(tab) {
    S.activeTab = tab;
    document.querySelectorAll(".nav-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${tab}`));
    if (!S.appMode && $("upgradeBanner")) {
      const showBanner = tab !== "overview" && !sessionStorage.getItem("okv_dismiss_upgrade");
      $("upgradeBanner").style.display = showBanner ? "block" : "none";
    }
    if (window.location.hash !== `#${tab}`) {
      history.replaceState(null, "", `#${tab}`);
    }
    if (tab === "wizard") initWizard();
    if (tab === "onboarding") refreshOnboardingView();
    if (tab === "drives" && S.appMode) refreshDrivesView();
    if (tab === "ai") refreshAiStatus();
    if (tab === "visual") refreshVisualHub();
    if (tab === "vectors") refreshVectorHub();
    if (tab === "gaps") refreshGapsData();
    if (tab === "torrents") refreshTorrentsData();
    if (tab === "network") refreshNetworkData();
  }

  const TECH_INFO_CATALOG = {
    lan_sharing: {
      title: "Offline LAN Sharing, RBAC, Caddy HTTPS & Device Pairing",
      summary: "Turns any OKV host PC into a secure, air-gapped household/team server with zero extra Python packages. Keeps `kiwix-serve` and `llama-server` private on 127.0.0.1 behind authenticated OKV proxy routes.",
      bullets: [
        "<strong>Default-Safe Security:</strong> Localhost (127.0.0.1) stays zero-login. Enabling <code>--lan</code> enforces deny-by-default <code>scrypt</code> authentication, SHA-256-hashed <code>HttpOnly; SameSite=Lax</code> cookies, CSRF protection, and Bearer device tokens.",
        "<strong>Separate Persistent DB:</strong> Users, groups, profiles, devices, invites &amp; audit logs live in <code>&lt;vault&gt;/lan/okv-access.sqlite</code> — rebuilding <code>vault.db</code> never wipes accounts.",
        "<strong>Optional Read-Only Kiosk:</strong> Off by default. When turned on in the wizard, unauthenticated guests can search + browse proxied Kiwix + approved reference packs only (AI, voice, SQL, exports &amp; admin stay blocked).",
        "<strong>Local HTTPS via Caddy (:8443):</strong> Bundled single binary (`caddy-windows/linux/macos` + `mkcert`) terminates local TLS so phones unlock microphone (Whisper STT) and clipboard APIs without root/port-443 prompts.",
        "<strong>Host-Console Lock:</strong> Destructive routes (drive clean, DB remove, installer, config, lockdown, backup import) stay locked to <code>127.0.0.1</code> even for Admins unless explicitly enabled.",
      ],
      codeLabel: "CLI commands for Offline LAN Sharing",
      code: "python scripts/okv.py network setup --vault D:\\OfflineKnowledgeVault\npython scripts/okv.py network users add alice --groups adults --vault D:\\OfflineKnowledgeVault\npython scripts/okv.py network pair --group kids --label \"Family iPad\" --vault D:\\OfflineKnowledgeVault\npython scripts/okv.py network serve --vault D:\\OfflineKnowledgeVault",
    },
    top_torrents: {
      title: "Drive-Adaptive Top Open Torrents Strategy",
      summary: "Automatically maintains scored open-licensed torrents across 8 categories (Kiwix, Academic Torrents, official Linux trackers, PirateFace GGUFs, OSM, Internet Archive) and caps payload usage by drive tier.",
      bullets: [
        "<strong>Drive-Size Curve:</strong> 2–16 GB = <code>0%</code> (metadata magnet index only, &lt;5 MB) · 64 GB = <code>10%</code> (≤2 GB/item) · 256 GB = <code>15%</code> (≤12 GB) · 1 TB = <code>20%</code> (≤60 GB) · 4 TB = <code>25%</code> (≤250 GB) · 8 TB = <code>30%</code> (≤500 GB) · 16 TB+ = <code>35%</code>.",
        "<strong>Composite Score (0–100):</strong> 35% Swarm Health (seeders + webseeds) + 30% Freshness + 20% Utility Density (<code>authority / log2(GB + 2)</code>) + 15% Integrity/Open Licensing.",
        "<strong>Anti-Thrash Hysteresis Guard:</strong> Pinned favorites are never evicted; healthy incumbents are only pruned if budget is exceeded AND a challenger beats them by ≥15 points (or same-family upgrade arrives).",
        "<strong>Safe Sync:</strong> Uses bundled <code>aria2c --seed-time=0 --check-integrity=true</code> with HTTP webseed fallback and strict 5% drive safety headroom.",
      ],
      codeLabel: "CLI commands for Top Torrents",
      code: "python scripts/okv.py torrents refresh\npython scripts/okv.py torrents plan --drive-gb 8000\npython scripts/okv.py torrents pin tor-osm-planet-pbf --vault D:\\OfflineKnowledgeVault\npython scripts/okv.py torrents sync --vault D:\\OfflineKnowledgeVault --dry-run",
    },
    workflow_gaps: {
      title: "Living Workflow Gaps Tracker (gaps.yaml → GitHub Pages)",
      summary: "Every missing dataset, tool, or workflow step lives in gaps.yaml at the repository root and auto-publishes to GitHub Pages (site/data/gaps.json) on every push to main.",
      bullets: [
        "<strong>Update via CLI:</strong> <code>python scripts/okv.py gaps add --title \"...\" --category tools --status open --summary \"...\"</code> or <code>okv gaps set --id &lt;id&gt; --status filled</code>.",
        "<strong>Update via API / Web UI:</strong> <code>GET /api/gaps</code> and <code>POST /api/gaps/update</code> update <code>gaps.yaml</code> live from the local OKV app.",
        "<strong>Agentic Discovery:</strong> AI agents inspect gaps directly via the <code>get_vault_gaps</code> OpenAI/MCP tool or <code>python ai/hermes/okv_hermes_tools.py gaps</code>.",
        "<strong>Auto-Published:</strong> Running <code>okv build-site</code> (and GitHub Actions Deploy Pages) regenerates <code>site/data/gaps.json</code> and embeds it in <code>vault-data.js</code>.",
      ],
      codeLabel: "CLI commands to inspect or update gaps",
      code: "python scripts/okv.py gaps list\npython scripts/okv.py gaps add --title \"Offline HAM digital modes\" --category knowledge --priority medium --summary \"Add WSJT-X & fldigi manuals.\"\npython scripts/okv.py gaps set --id gap-pdf-embedded-images --status filled\npython scripts/okv.py build-site",
    },
    overview_arch: {
      title: "Architecture & Offline Stack",
      summary: "Single-dependency Python application (Python 3.10+ and PyYAML only) with zero-install browser fallback and native Android USB-C companion APK.",
      bullets: [
        "<strong>Search &amp; Readers:</strong> Embedded SQLite3 FTS5 (BM25 + Porter stemming) + Kiwix (<code>kiwix-serve</code>) for full-text ZIM archives locally or over LAN.",
        "<strong>Local AI &amp; Agents:</strong> <code>llama.cpp</code> (Windows/macOS Metal/Linux), <code>stable-diffusion.cpp</code>, Hermes Agent, 7 <code>SOUL.md</code> personas, 18 toggleable <code>SKILL.md</code> packs &amp; stdlib MCP stdio server.",
        "<strong>Integrity &amp; Transfers:</strong> Resumable HTTP 206 downloads, RFC 5854 Metalink multi-mirror auto-failover, SHA-256 verification &amp; 1-click PDF/PNG/SVG/CSV/JSON/aria2c export.",
        "<strong>Cross-Platform Format:</strong> GPT + <code>exFAT</code> (128 KB clusters) gives native read/write across Windows, macOS, Linux, and Android with no 4 GiB file limit.",
      ],
    },
    manual_cli: {
      title: "Manual CLI & Standalone Install",
      summary: "Prefer running commands yourself or installing without Python? Use the source CLI below or grab standalone binaries &amp; OKV-ANDROID.apk from GitHub Releases.",
      bullets: [
        "<strong>Sole external package:</strong> <code>pyyaml&gt;=6</code> (everything else uses the Python 3.10+ standard library).",
        "<strong>Connected-drive diagnostics:</strong> Run <code>python scripts/okv.py doctor --vault &lt;drive&gt;</code> or <code>okv onboard</code> on any new computer.",
        "<strong>Models-only sync:</strong> Run <code>python scripts/okv.py sync --dest &lt;drive&gt; --models-only --sync-remote</code> to pull latest GGUFs and prune old versions if space is tight.",
      ],
      codeLabel: "Quick-Start Terminal Commands",
      code: "git clone https://github.com/maximusmaximus/offline-knowledge-vault.git\ncd offline-knowledge-vault\npip install -r requirements.txt\n\n# Launch Web UI + First-Run Drive Setup Wizard\npython scripts/okv.py serve --wizard",
    },
    cat_reference: {
      title: "Encyclopedias, Medicine &amp; Field Manuals — Specs",
      summary: "Served offline via bundled Kiwix (kiwix-serve) and indexed in SQLite3 FTS5 for instant full-text search and citations.",
      bullets: [
        "<strong>Wikipedia &amp; Reference:</strong> Wikipedia EN (full maxi with images or compact mini), 7 world-language editions, Wiktionary, Wikivoyage &amp; Wikidata.",
        "<strong>Medical &amp; Trauma:</strong> WikiMed, MedlinePlus, CDC Yellow Book, NHS Medicines &amp; Borden Institute combat/trauma textbooks.",
        "<strong>Field Manuals &amp; Repair:</strong> T.REX ARMS Field Manual Vault (all 6,472 U.S. military publications in ZIM, Markdown, PDF &amp; EPUB), iFixit &amp; Survivor Library.",
      ],
    },
    cat_maps: {
      title: "World Maps, Elevation &amp; Navigation — Specs",
      summary: "Vector basemaps, raw OSM PBF extracts, global elevation tiles, geocoding indexes, and nautical/aviation charts.",
      bullets: [
        "<strong>Global Basemaps &amp; Terrain:</strong> Protomaps planet vector PMTiles, OpenStreetMap planet + Geofabrik continent PBFs &amp; Mapterhorn global elevation tiles.",
        "<strong>Geocoding &amp; Topos:</strong> Photon planet offline address/POI search index &amp; USGS 1:24k topographic quads.",
        "<strong>Navigation &amp; GIS:</strong> Organic Maps, OsmAnd, NOAA nautical ENCs, FAA VFR charts, <code>pmtiles</code> CLI &amp; QGIS desktop GIS.",
      ],
    },
    cat_ai: {
      title: "Private Offline AI &amp; Visual Stack — Specs",
      summary: "Runs 100% locally via llama.cpp and stable-diffusion.cpp with zero external API calls and strict stock vs. uncensored track isolation.",
      bullets: [
        "<strong>Text Models (GGUF):</strong> Gemma 3/4, Qwen 3.5/4, gpt-oss 20B &amp; live PirateFace Top-5 Stock + Top-5 Uncensored/Abliterated models (270M up to 35B MoE).",
        "<strong>Visual Search &amp; Generation:</strong> Offline image search across ZIM illustrations &amp; local folders (FTS5 + SigLIP2) plus <code>sd-cli</code> router for FLUX.3 Klein, FLUX.2 Klein, Z-Image-Turbo &amp; Qwen-Image-2.1.",
        "<strong>Agent Tooling:</strong> Hermes Agent, 7 <code>SOUL.md</code> personas, 18 toggleable <code>SKILL.md</code> packs, sub-agent spawning &amp; stdio MCP server.",
      ],
    },
    cat_education: {
      title: "Books, LibreTexts, Open Libraries &amp; Internet Archive — Specs",
      summary: "All 13/13 English LibreTexts libraries, Open Textbook Library, archival literature, academic paper corpora, and curated public-domain Internet Archive subsets.",
      bullets: [
        "<strong>LibreTexts &amp; Open Textbooks:</strong> Complete 13/13 LibreTexts ZIMs (Bio, Chem, Eng, Geo, K-12, Math, Med, Phys, Workforce, Humanities, Social Sciences, Business &amp; Stats) + Open Textbook Library (1,500+ peer-reviewed textbooks) &amp; OpenStax.",
        "<strong>Books &amp; Courses:</strong> Project Gutenberg (EN &amp; multilingual), OneMoreLibrary Multilingual, African Storybook, LibriVox, Khan Academy, MIT OCW, CrashCourse, TED &amp; PhET labs.",
        "<strong>Internet Archive &amp; Dev Docs:</strong> Curated open-download subsets via <code>okv archive-sync</code> (Folkscanomy Electronics/Agriculture/Culinary/Science, Automotive Manuals, Bitsavers &amp; USDA Agricultural) plus Stack Overflow, PubMed, arXiv, Columbia Stacks, PlanetMath &amp; DevDocs.",
      ],
    },
    cat_os: {
      title: "Linux OS Fleet &amp; Home Assistant — Specs",
      summary: "Bootable desktop/server/rescue ISO images plus local-only Home Assistant OS images and zero-Google-Play Android companion APK.",
      bullets: [
        "<strong>Mainstream Desktops &amp; Servers:</strong> Ubuntu 26.04.1 LTS (Desktop &amp; Server), Xubuntu, Lubuntu, Linux Mint Xfce &amp; Debian Live.",
        "<strong>Ultra-Light &amp; Rescue ISOs:</strong> Alpine, Tiny Core, Void, Arch, Tails, SystemRescue, MX Linux &amp; antiX.",
        "<strong>Home Assistant:</strong> Home Assistant OS (x86-64, Raspberry Pi 5/4, Proxmox/KVM QCOW2), Core &amp; Android APK.",
      ],
    },
    cat_apps: {
      title: "Open-Source Apps &amp; 3D Fabrication — Specs",
      summary: "Cross-platform Windows/Linux/macOS/Android installers plus 10,000+ CC0/open-source STL/CAD libraries and offline slicers.",
      bullets: [
        "<strong>Office, Security &amp; Comms:</strong> LibreOffice, Calibre, Firefox ESR, Thunderbird, KeePassXC/DX, VeraCrypt, Syncthing, Briar, Meshtastic &amp; SDR++.",
        "<strong>Creative, CAD &amp; Dev:</strong> FreeCAD, KiCad, OpenSCAD, Blender, GIMP, VLC, FFmpeg, VSCodium, Git, Python, 7-Zip, MultiPar, Rufus &amp; Ventoy.",
        "<strong>3D Printing:</strong> Thingi10K (10,000 STLs + renders), BOSL2, Gridfinity, NASA 3D, Voron 2.4, FreeCAD-library, PolyHaven CC0, OrcaSlicer &amp; PrusaSlicer.",
      ],
    },
    drive_sizing: {
      title: "Drive Formatting, Headroom &amp; Fit Rules",
      summary: "OKV strictly checks free capacity and filesystem limits before transferring a single byte.",
      bullets: [
        "<strong>Recommended format:</strong> GPT partition + <code>exFAT</code> with <code>128 KB</code> clusters (works read/write on Windows, macOS, Linux &amp; Android, no 4 GiB FAT32 file cap).",
        "<strong>Reserved headroom:</strong> Every preset leaves 5%–10% free space for indexes, partial resumes, and atomic updates (plus optional per-drive GB cap).",
        "<strong>Cross-platform runtimes:</strong> Every kit automatically stages Windows, macOS, Linux, and Android launchers + SQLite FTS5 <code>vault.db</code>.",
      ],
      codeLabel: "Recommended Cross-Platform Format Commands",
      code: "# Windows (PowerShell as Admin, replace E with your drive letter)\nFormat-Volume -DriveLetter E -FileSystem exFAT -AllocationUnitSize 131072 -NewFileSystemLabel \"OKV\"\n\n# Linux (replace /dev/sdX1)\nsudo mkfs.exfat -c 128K -L OKV /dev/sdX1",
    },
    auto_updates: {
      title: "Automatic Sync &amp; Tight-Space Model Upgrades",
      summary: "GitHub Actions checks all upstream publishers daily, while your local watcher keeps connected drives current automatically.",
      bullets: [
        "<strong>Plug-in &amp; 6-hour refresh:</strong> Reconnecting a drive (or keeping it plugged into <code>okv serve</code> / <code>okv watch</code>) pulls fresh catalog metadata and plans updates automatically.",
        "<strong>Latest AI models without running out of space:</strong> Detects both Hugging Face LFS SHA-256 refreshes and newer same-family generations (chat LLMs &amp; image GGUFs) while keeping stock/uncensored tracks separate.",
        "<strong>Safe eviction:</strong> Downloads &amp; SHA-256-verifies atomically when space permits; on tight drives, verifies live upstream URL &amp; size first before clearing only closest-size previous model versions.",
      ],
      codeLabel: "Run Model-Only Update Manually",
      code: "python scripts/okv.py sync --dest \"D:\\OfflineKnowledgeVault\" --models-only --sync-remote",
    },
    cross_platform: {
      title: "Cross-Platform Launchers &amp; Android USB-C App",
      summary: "Every staged vault carries self-contained boot scripts, native Android companion tooling, and a zero-install HTML fallback.",
      bullets: [
        "<strong>Desktop Launchers:</strong> <code>OKV-START-WINDOWS.cmd</code> / <code>.ps1</code>, <code>OKV-START-MACOS.command</code> (Apple Silicon Metal ready) &amp; <code>okv-start-linux.sh</code> launch the guided Machine Setup walkthrough &amp; error debugger.",
        "<strong>Android USB-C (<code>OKV-ANDROID.apk</code>):</strong> Native Android 8–16 APK auto-detects plugged-in drives, queries <code>vault.db</code> via native SQLite3 FTS5, scores phone GGUFs, shares over Wi-Fi hotspot &amp; 1-tap installs Kiwix, Organic Maps, PocketPal AI &amp; Maid AI.",
        "<strong>Locked-down machines:</strong> Open <code>index.html</code> directly in any browser with zero installation or admin rights.",
      ],
    },
    kit_2: {
      title: "2 GB Grab-and-Go Kit — Technical Specs",
      summary: "Fits on almost any spare thumb drive with emergency reference, medical basics, and an ultra-compact local AI.",
      bullets: [
        "<strong>Knowledge:</strong> Emergency Wikipedia mini, WikiMed mini, first-aid &amp; water/food/knots survival ZIMs.",
        "<strong>AI &amp; Runtimes:</strong> Gemma 3 270M IT (Q4_K_M GGUF) + Windows/Linux/macOS readers &amp; <code>OKV-ANDROID.apk</code>.",
      ],
    },
    kit_64: {
      title: "64 GB Pocket Kit — Technical Specs",
      summary: "Ideal for a pocket USB-C flash drive or phone microSD card.",
      bullets: [
        "<strong>Knowledge:</strong> Full Wikipedia mini, WikiMed, iFixit, Appropedia, DevDocs &amp; ArchWiki.",
        "<strong>AI &amp; Mobile:</strong> Qwen 3.5 2B GGUF + regional offline maps + bundled Android companion APKs (Kiwix, Organic Maps, Maid AI).",
      ],
    },
    kit_256: {
      title: "256 GB Household Kit — Technical Specs",
      summary: "Everyday home offline workstation with full illustrated English Wikipedia and dual local AI models.",
      bullets: [
        "<strong>Knowledge &amp; Maps:</strong> Full Wikipedia EN maxi (with photos), Wiktionary, open textbooks, NOAA nautical charts &amp; Debian DVD.",
        "<strong>AI &amp; Runtimes:</strong> Qwen 3.5 4B + Gemma 4 E2B GGUFs + PocketPal AI APK &amp; cross-platform runtimes.",
      ],
    },
    kit_1000: {
      title: "1 TB Library Kit — Technical Specs",
      summary: "Full family library, global vector maps, smart-home OS, and core open-source software.",
      bullets: [
        "<strong>Knowledge &amp; Maps:</strong> Project Gutenberg EN, Stack Overflow, Protomaps global vector planet &amp; North America OSM.",
        "<strong>Systems &amp; AI:</strong> Home Assistant OS, Gemma 4 E4B/12B + Qwen 3.5 9B, BOSL2/Gridfinity 3D libraries, OrcaSlicer &amp; core FOSS apps.",
      ],
    },
    kit_4000: {
      title: "4 TB Archive Kit — Technical Specs",
      summary: "Deep archive with all 6,472 U.S. military field manuals, terrain elevation, full Linux fleet, and offline image generation.",
      bullets: [
        "<strong>Archives &amp; 3D:</strong> T.REX ARMS Field Manual Vault (ZIM + PDF/EPUB), Mapterhorn terrain, Survivor Library &amp; Thingi10K (10,000 STLs).",
        "<strong>OS, Software &amp; AI:</strong> Ubuntu 26.04 LTS + lightweight Linux ISOs, full desktop FOSS suite, Hermes Agent, <code>sd.cpp</code> (FLUX/Z-Image/Qwen-Image) &amp; 26B–27B LLMs.",
      ],
    },
    kit_8000: {
      title: "8 TB Expedition Vault — Technical Specs",
      summary: "Maximum-capacity offline civilization archive leaving ~630+ GB headroom on an 8 TB exFAT NVMe.",
      bullets: [
        "<strong>Bulk Science &amp; OS Mirrors:</strong> Debian apt mirror, PubMed Central OA, arXiv STEM, OpenAlex, MIT OCW, LibriVox, USGS Topos &amp; full planetary maps.",
        "<strong>Flagship AI &amp; 3D:</strong> PirateFace Top-5 Stock &amp; Uncensored models up to 35B MoE (Qwen 4 35B-A3B, Gemma 4 26B) + full 3D fabrication libraries.",
      ],
    },
  };

  function openTechInfo(key) {
    const info = TECH_INFO_CATALOG[key];
    if (!info || !$("techInfoModal")) return;
    $("techInfoTitle").innerHTML = info.title;
    $("techInfoSummary").innerHTML = info.summary || "";
    $("techInfoBullets").innerHTML = (info.bullets || []).map((b) => `<li>${b}</li>`).join("");
    const codeWrap = $("techInfoCodeWrap");
    if (info.code) {
      codeWrap.style.display = "block";
      $("techInfoCodeLabel").textContent = info.codeLabel || "Commands";
      $("techInfoCode").textContent = info.code;
      $("btnTechInfoCopy").onclick = () => copyText(info.code, "Copied commands to clipboard!");
    } else {
      codeWrap.style.display = "none";
    }
    openModal("techInfoModal");
  }

  function renderOverview() {
    if (!$("view-overview")) return;
    const ms = (S.boot && S.boot.metrics && S.boot.metrics.summary) || {};
    const tot = S.allItems.length || ms.total_entries || 0;
    const okCnt = ms.live_ok != null ? ms.live_ok : S.allItems.filter((i) => i.status === "ok").length;
    const errCnt = ms.live_error != null ? ms.live_error : S.allItems.filter((i) => i.status === "error").length;
    if ($("ovStatTotal")) $("ovStatTotal").textContent = String(tot);
    if ($("ovStatLive")) $("ovStatLive").textContent = errCnt === 0 ? `${okCnt} OK` : `${okCnt} OK · ${errCnt} err`;
    if ($("ovStatCadence") && ms.observed_median_days != null) {
      $("ovStatCadence").textContent = `${ms.observed_median_days}d avg`;
    }

    const kitSpecs = [
      {
        tier: 2,
        infoKey: "kit_2",
        label: "2 GB Grab-and-Go",
        blurb: "Emergency encyclopedias, first-aid basics, and a tiny private AI for any spare flash drive.",
      },
      {
        tier: 64,
        infoKey: "kit_64",
        label: "64 GB Pocket",
        blurb: "Pocket-sized Wikipedia, repair guides, regional maps, Android apps, and a fast everyday AI.",
      },
      {
        tier: 256,
        infoKey: "kit_256",
        label: "256 GB Household",
        blurb: "Full illustrated Wikipedia, textbooks, local maps, and stronger offline AI for home use.",
      },
      {
        tier: 1000,
        infoKey: "kit_1000",
        label: "1 TB Library",
        blurb: "Classic books, global maps, coding Q&A, smart-home software, core apps, and 3D printing tools.",
      },
      {
        tier: 4000,
        infoKey: "kit_4000",
        label: "4 TB Archive",
        blurb: "All 6,472 field manuals, world terrain, Linux rescue systems, 10,000 3D models, and offline image AI.",
      },
      {
        tier: 8000,
        infoKey: "kit_8000",
        label: "8 TB Expedition Vault",
        blurb: "Everything above plus major science libraries, video courses, and our largest private AI models.",
      },
    ];

    if ($("ovKitGrid")) {
      $("ovKitGrid").innerHTML = kitSpecs
        .map((ks) => {
          const items = S.allItems.filter((it) => (it.tiers || []).includes(ks.tier));
          const bytes = items.reduce((a, it) => a + (it.effective_bytes || 0), 0);
          return `
            <div class="ov-kit">
              <button class="info-i-btn" type="button" data-tech-info="${ks.infoKey}" aria-label="Technical specs for ${esc(ks.label)}" title="Technical specs">i</button>
              <div class="ov-kit-top">
                <span class="ov-kit-size">${esc(ks.label)}</span>
                <span class="ov-kit-meta">${items.length} sources · ${esc(humanBytes(bytes))}</span>
              </div>
              <p class="ov-card-p" style="font-size:13px;">${esc(ks.blurb)}</p>
              <div style="margin-top:auto;padding-top:8px;">
                <button class="btn btn-sm" data-ov-tier="${ks.tier}">Preview Kit →</button>
              </div>
            </div>`;
        })
        .join("");

      $("ovKitGrid").querySelectorAll("[data-ov-tier]").forEach((btn) => {
        btn.onclick = () => {
          const t = btn.getAttribute("data-ov-tier");
          $("qInput").value = "";
          $("fCategory").value = "";
          $("fTier").value = t;
          switchTab("search");
          runSearch();
        };
      });
    }

    document.querySelectorAll("[data-tech-info]").forEach((btn) => {
      btn.onclick = (e) => {
        e.stopPropagation();
        openTechInfo(btn.getAttribute("data-tech-info"));
      };
    });
    document.querySelectorAll("[data-ov-jump]").forEach((btn) => {
      btn.onclick = () => switchTab(btn.getAttribute("data-ov-jump"));
    });
    document.querySelectorAll("[data-ov-cat]").forEach((card) => {
      card.onclick = (e) => {
        if (e.target && e.target.closest("[data-tech-info]")) return;
        const cat = card.getAttribute("data-ov-cat") || "";
        const q = card.getAttribute("data-ov-q") || "";
        $("fTier").value = "";
        $("fCategory").value = cat;
        $("qInput").value = q;
        switchTab("search");
        runSearch();
      };
    });
    if ($("btnOvInstallApp")) {
      $("btnOvInstallApp").onclick = () => openModal("upgradeModal");
    }
    const copyAgentPrompt = async (triggerBtn) => {
      const txt = ($("ovAgentPrompt") && $("ovAgentPrompt").textContent.trim()) || "";
      await copyText(txt, "Agent prompt copied! Paste it into your AI coding agent.");
      if (triggerBtn) {
        const orig = triggerBtn.textContent;
        triggerBtn.textContent = "✓ Prompt Copied!";
        setTimeout(() => { triggerBtn.textContent = orig; }, 2200);
      }
    };
    if ($("btnOvCopyAgent")) {
      $("btnOvCopyAgent").onclick = () => copyAgentPrompt($("btnOvCopyAgent"));
    }
    if ($("btnOvHeroCopyAgent")) {
      $("btnOvHeroCopyAgent").onclick = () => {
        copyAgentPrompt($("btnOvHeroCopyAgent"));
        const card = $("ovAgentPrompt");
        if (card && card.scrollIntoView) card.scrollIntoView({ behavior: "smooth", block: "center" });
      };
    }
    if ($("btnOvCopyQuick")) {
      $("btnOvCopyQuick").onclick = async () => {
        const txt = ($("ovQuickCode") && $("ovQuickCode").textContent.trim()) || "";
        await copyText(txt, "Copied terminal commands to clipboard!");
      };
    }

    const GAPS_AGENT_PROMPT = "Inspect gaps.yaml in https://github.com/maximusmaximus/offline-knowledge-vault using `python scripts/okv.py gaps list` (or the `get_vault_gaps` MCP tool). Help me prioritize the top open workflow gaps, implement or download the missing books/tools/features, run tests, mark completed gaps `filled` via `okv gaps set --id <id> --status filled`, and rebuild GitHub Pages (`okv build-site`).";
    if ($("btnOvCopyGapsPrompt")) {
      $("btnOvCopyGapsPrompt").onclick = () => copyText(GAPS_AGENT_PROMPT, "Copied Gaps Agent Prompt to clipboard!");
    }
    if ($("btnGapsCopyPrompt")) {
      $("btnGapsCopyPrompt").onclick = () => copyText(GAPS_AGENT_PROMPT, "Copied Gaps Agent Prompt to clipboard!");
    }
    document.querySelectorAll("[data-ov-gap-filter]").forEach((btn) => {
      btn.onclick = () => {
        S.ovGapFilter = btn.getAttribute("data-ov-gap-filter") || "open";
        document.querySelectorAll("[data-ov-gap-filter]").forEach((b) => b.classList.toggle("btn-primary", b === btn));
        renderGapsViews();
      };
    });
    if ($("gapsFilterStatus")) $("gapsFilterStatus").onchange = renderGapsViews;
    if ($("gapsFilterCategory")) $("gapsFilterCategory").onchange = renderGapsViews;
    if ($("gapsSearchInput")) $("gapsSearchInput").oninput = renderGapsViews;
    if ($("btnGapsRefresh")) $("btnGapsRefresh").onclick = refreshGapsData;
    if ($("btnGapSave")) {
      $("btnGapSave").onclick = async () => {
        const title = ($("gapFormTitle") && $("gapFormTitle").value || "").trim();
        if (!title) { toast("Enter a gap title first.", "warn"); return; }
        const payload = {
          title,
          category: $("gapFormCategory") ? $("gapFormCategory").value : "workflow",
          status: $("gapFormStatus") ? $("gapFormStatus").value : "open",
          priority: $("gapFormPriority") ? $("gapFormPriority").value : "medium",
          summary: ($("gapFormSummary") && $("gapFormSummary").value || "").trim(),
          how_to_fill: ($("gapFormHowTo") && $("gapFormHowTo").value || "").trim(),
        };
        if (!S.appMode) {
          const cliCmd = `python scripts/okv.py gaps add --title "${title.replace(/"/g, '\\"')}" --category ${payload.category} --status ${payload.status} --priority ${payload.priority} --summary "${payload.summary.replace(/"/g, '\\"')}"`;
          await copyText(cliCmd, "Static GitHub Pages mode: copied CLI command to update gaps.yaml!");
          return;
        }
        try {
          const r = await apiPost("/api/gaps/update", payload);
          if (r.ok) {
            toast(`Saved gap "${r.gap.id}" to gaps.yaml!`, "ok");
            if ($("gapFormTitle")) $("gapFormTitle").value = "";
            if ($("gapFormSummary")) $("gapFormSummary").value = "";
            if ($("gapFormHowTo")) $("gapFormHowTo").value = "";
            refreshGapsData();
          } else {
            toast(r.error || "Could not save gap", "err");
          }
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
  }

  async function refreshGapsData() {
    if (S.appMode) {
      try {
        S.gapsData = await apiGet("/api/gaps");
      } catch (_) {
        S.gapsData = (S.boot && S.boot.gaps) || { counts: { open: 0, in_progress: 0, filled: 0, total: 0, completion_pct: 0 }, gaps: [] };
      }
    } else {
      S.gapsData = (S.boot && S.boot.gaps) || null;
      if (!S.gapsData && window.location.protocol.startsWith("http")) {
        try {
          const r = await fetch("data/gaps.json");
          if (r.ok) S.gapsData = await r.json();
        } catch (_) {}
      }
      if (!S.gapsData) S.gapsData = { counts: { open: 0, in_progress: 0, filled: 0, total: 0, completion_pct: 0 }, gaps: [] };
    }
    renderGapsViews();
  }

  function _gapStatusBadge(st) {
    if (st === "filled") return `<span class="badge ok">FILLED</span>`;
    if (st === "in_progress") return `<span class="badge warn">IN PROGRESS</span>`;
    return `<span class="badge err">OPEN</span>`;
  }

  function renderGapsViews() {
    const data = S.gapsData || { counts: { open: 0, in_progress: 0, filled: 0, total: 0, completion_pct: 0 }, gaps: [] };
    const c = data.counts || { open: 0, in_progress: 0, filled: 0, total: 0, completion_pct: 0 };
    const allGaps = data.gaps || [];

    if ($("tabBadgeGaps")) {
      const activeCnt = (c.open || 0) + (c.in_progress || 0);
      $("tabBadgeGaps").textContent = String(activeCnt);
      $("tabBadgeGaps").style.display = activeCnt > 0 ? "inline" : "none";
    }
    if ($("ovGapsOpenCount")) $("ovGapsOpenCount").textContent = String(c.open || 0);
    if ($("ovGapsProgCount")) $("ovGapsProgCount").textContent = String(c.in_progress || 0);
    if ($("ovGapsFilledCount")) $("ovGapsFilledCount").textContent = String(c.filled || 0);

    // 1. Overview (GitHub Pages landing) concise cards
    if ($("ovGapsGrid")) {
      const flt = S.ovGapFilter || "open";
      const shown = allGaps.filter((g) => flt === "all" || g.status === flt).slice(0, 6);
      $("ovGapsGrid").innerHTML = shown.length
        ? shown.map((g) => `
            <div class="ov-card">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;flex-wrap:wrap;">
                <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                  ${_gapStatusBadge(g.status)}
                  <span class="chip">${esc(g.category)}</span>
                  <span class="chip">${esc(g.priority)}</span>
                </div>
                <small style="color:var(--text-muted);font-family:var(--mono);font-size:10.5px;">${esc(g.updated_at || "")}</small>
              </div>
              <h4 style="margin:0 0 6px;">${esc(g.title)}</h4>
              <p class="ov-card-p" style="margin:0 0 8px;">${esc(g.summary)}</p>
              ${g.how_to_fill ? `<div style="font-size:11.3px;color:var(--text-dim);"><strong>Next step:</strong> ${esc(g.how_to_fill)}</div>` : ""}
            </div>`).join("")
        : `<div class="ov-card" style="grid-column:1/-1;"><p class="ov-card-p" style="margin:0;">No workflow gaps in this filter. All caught up!</p></div>`;
    }

    // 2. Full Gaps & Roadmap Tab
    if ($("gapsKpiBar")) {
      $("gapsKpiBar").innerHTML = `
        <div class="kpi-card"><div class="kpi-label">Open Gaps</div><div class="kpi-val">${c.open || 0}</div><div class="kpi-sub">Actionable items missing from workflow</div></div>
        <div class="kpi-card"><div class="kpi-label">In Progress</div><div class="kpi-val">${c.in_progress || 0}</div><div class="kpi-sub">Actively syncing or building now</div></div>
        <div class="kpi-card"><div class="kpi-label">Filled Gaps</div><div class="kpi-val">${c.filled || 0}</div><div class="kpi-sub">${c.completion_pct || 0}% of tracked roadmap closed</div></div>
        <div class="kpi-card"><div class="kpi-label">Last Updated</div><div class="kpi-val" style="font-size:16px;">${esc(data.updated_at || "Live")}</div><div class="kpi-sub">Source: <code>gaps.yaml</code></div></div>`;
    }
    if ($("gapsFullList")) {
      const fSt = $("gapsFilterStatus") ? $("gapsFilterStatus").value : "";
      const fCat = $("gapsFilterCategory") ? $("gapsFilterCategory").value : "";
      const fQ = ($("gapsSearchInput") && $("gapsSearchInput").value || "").trim().toLowerCase();
      const filtered = allGaps.filter((g) => {
        if (fSt && g.status !== fSt) return false;
        if (fCat && g.category !== fCat) return false;
        if (fQ && !`${g.id} ${g.title} ${g.summary} ${g.how_to_fill} ${(g.catalog_ids || []).join(" ")}`.toLowerCase().includes(fQ)) return false;
        return true;
      });
      $("gapsFullList").innerHTML = filtered.length
        ? filtered.map((g) => {
            const cids = (g.catalog_ids || []).map((id) => `<span class="chip">${esc(id)}</span>`).join(" ");
            const quickBtns = S.appMode
              ? `<div style="display:flex;gap:5px;flex-shrink:0;">
                   ${g.status !== "filled" ? `<button class="btn btn-sm btn-success gap-set-btn" data-gap-id="${esc(g.id)}" data-gap-st="filled">Mark Filled</button>` : ""}
                   ${g.status === "filled" ? `<button class="btn btn-sm gap-set-btn" data-gap-id="${esc(g.id)}" data-gap-st="open">Re-Open</button>` : ""}
                 </div>`
              : "";
            return `
              <div style="padding:10px 12px;border:1px solid var(--border);border-radius:8px;background:var(--bg-elev);">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;flex-wrap:wrap;">
                  <div>
                    ${_gapStatusBadge(g.status)}
                    <strong style="margin-left:4px;">${esc(g.title)}</strong>
                    <span class="chip">${esc(g.category)}</span>
                    <span class="chip">${esc(g.priority)}</span>
                    <code style="font-size:11px;color:var(--text-muted);margin-left:4px;">${esc(g.id)}</code>
                  </div>
                  ${quickBtns}
                </div>
                <p style="margin:6px 0 4px;font-size:12.6px;color:var(--text);">${esc(g.summary)}</p>
                ${g.workflow_impact ? `<div style="font-size:11.8px;color:var(--text-dim);margin-bottom:3px;"><strong>Impact:</strong> ${esc(g.workflow_impact)}</div>` : ""}
                ${g.how_to_fill ? `<div style="font-size:11.8px;color:var(--text-dim);margin-bottom:5px;"><strong>How to fill:</strong> ${esc(g.how_to_fill)}</div>` : ""}
                ${cids ? `<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:4px;">${cids}</div>` : ""}
              </div>`;
          }).join("")
        : `<div style="color:var(--text-muted);font-size:12.5px;">No gaps match those filters.</div>`;

      $("gapsFullList").querySelectorAll(".gap-set-btn").forEach((b) => {
        b.onclick = async () => {
          try {
            const r = await apiPost("/api/gaps/update", { id: b.dataset.gapId, status: b.dataset.gapSt });
            if (r.ok) { toast(`Updated ${b.dataset.gapId} -> ${b.dataset.gapSt}`, "ok"); refreshGapsData(); }
          } catch (ex) { toast(ex.message, "err"); }
        };
      });
    }
  }

  // ==================== DRIVE-ADAPTIVE TOP OPEN TORRENTS ====================

  const TOR_TIERS_CLIENT = [
    { maxGb: 24, label: "2 GB – 16 GB (Metadata Only)", pct: 0, maxSingleGb: 0, maxCount: 0 },
    { maxGb: 120, label: "64 GB Pocket Drive", pct: 10, maxSingleGb: 2, maxCount: 5 },
    { maxGb: 480, label: "256 GB Household Drive", pct: 15, maxSingleGb: 12, maxCount: 12 },
    { maxGb: 1800, label: "1 TB Library Drive", pct: 20, maxSingleGb: 60, maxCount: 30 },
    { maxGb: 5500, label: "4 TB Archive Drive", pct: 25, maxSingleGb: 250, maxCount: 80 },
    { maxGb: 11000, label: "8 TB Expedition Vault", pct: 30, maxSingleGb: 500, maxCount: 150 },
    { maxGb: Infinity, label: "16 TB+ Master Archive", pct: 35, maxSingleGb: 1000, maxCount: 250 },
  ];

  function _clientPlanTorrents(torrentsData, capGb, overridePct) {
    const items = (torrentsData && torrentsData.torrents) || [];
    const cats = (torrentsData && torrentsData.categories) || {};
    const tier = TOR_TIERS_CLIENT.find((t) => capGb <= t.maxGb) || TOR_TIERS_CLIENT[TOR_TIERS_CLIENT.length - 1];
    const pct = overridePct != null ? overridePct : tier.pct;
    const capB = capGb * 1e9;
    const headroom = capB * 0.05;
    const budgetB = Math.max(0, (capB - headroom) * (pct / 100));
    const maxSingleB = (overridePct != null && pct > 0 && tier.maxSingleGb === 0 ? Math.max(1, (budgetB / 1e9) * 0.45) : tier.maxSingleGb) * 1e9;
    const maxCount = overridePct != null && pct > 0 && tier.maxCount === 0 ? 5 : tier.maxCount;
    const selected = new Set();
    const fams = new Set();
    let usedB = 0;
    const usedByCat = {};
    const tryAdd = (it) => {
      if (selected.has(it.id) || (it.family && fams.has(it.family))) return false;
      const sz = it.size_bytes || (it.size_gb || 1) * 1e9;
      if (sz > maxSingleB || selected.size >= maxCount || usedB + sz > budgetB) return false;
      selected.add(it.id);
      if (it.family) fams.add(it.family);
      usedB += sz;
      usedByCat[it.category] = (usedByCat[it.category] || 0) + sz;
      return true;
    };
    if (budgetB > 0 && maxCount > 0) {
      Object.keys(cats).forEach((cid) => {
        const cCap = budgetB * (cats[cid].weight || 0.1);
        items.filter((x) => x.category === cid).forEach((it) => {
          const sz = it.size_bytes || (it.size_gb || 1) * 1e9;
          if ((usedByCat[cid] || 0) + sz <= cCap) tryAdd(it);
        });
      });
      items.forEach((it) => tryAdd(it));
    }
    const byCat = {};
    Object.keys(cats).forEach((cid) => {
      const cSel = items.filter((x) => x.category === cid && selected.has(x.id));
      byCat[cid] = {
        title: cats[cid].title || cid,
        weight_pct: Math.round((cats[cid].weight || 0) * 1000) / 10,
        budget_human: humanBytes(budgetB * (cats[cid].weight || 0)),
        planned_count: cSel.length,
        planned_human: humanBytes(cSel.reduce((a, x) => a + (x.size_bytes || 0), 0)),
      };
    });
    return {
      policy: {
        tier_label: tier.label,
        torrent_pct: pct,
        effective_budget_human: humanBytes(budgetB),
        max_single_human: humanBytes(maxSingleB),
        max_count: maxCount,
        headroom_floor_human: humanBytes(headroom),
        mode: budgetB > 0 && maxCount > 0 ? "adaptive" : "metadata_only",
      },
      summary: {
        total_catalog_torrents: items.length,
        selected_payload_count: selected.size,
        metadata_only_count: items.length - selected.size,
        planned_payload_human: humanBytes(usedB),
        drive_share_pct: capB > 0 ? Math.round((usedB / capB) * 1000) / 10 : 0,
      },
      by_category: byCat,
      selected_ids: selected,
    };
  }

  function bindTorrentEventsOnce() {
    if (S._torBound) return;
    S._torBound = true;
    if ($("torDriveSelect")) {
      $("torDriveSelect").onchange = () => {
        S.torOverridePct = null;
        refreshTorrentsPlan();
      };
    }
    if ($("torPctOverride")) {
      $("torPctOverride").oninput = () => {
        S.torOverridePct = Number($("torPctOverride").value);
        if ($("torPctLabel")) $("torPctLabel").textContent = `Custom (${S.torOverridePct}%)`;
        refreshTorrentsPlan();
      };
    }
    if ($("btnTorAutoPct")) {
      $("btnTorAutoPct").onclick = () => {
        S.torOverridePct = null;
        refreshTorrentsPlan();
      };
    }
    if ($("torCatFilter")) $("torCatFilter").onchange = renderTorrentsTable;
    if ($("torSearchInput")) $("torSearchInput").oninput = renderTorrentsTable;
    if ($("btnTorRefresh")) {
      $("btnTorRefresh").onclick = async () => {
        toast("Refreshing live open torrent feeds (Kiwix, PirateFace, Academic Torrents)…");
        try {
          const r = await apiPost("/api/torrents/refresh", { include_live: true });
          S.torrentsData = r;
          toast(`Refreshed ${r.total_torrents} top open torrents (+${r.academic_torrents_live_added || 0} live Academic Torrents)!`, "ok");
          refreshTorrentsPlan();
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnTorSyncDry")) {
      $("btnTorSyncDry").onclick = async () => {
        try {
          const r = await apiPost("/api/torrents/sync", { dry_run: true, pct: S.torOverridePct });
          const sm = (r.plan && r.plan.summary) || {};
          toast(`Plan preview: ${sm.download_count || 0} download, ${sm.upgrade_count || 0} upgrade, ${sm.prune_count || 0} prune (${sm.download_human || "0 B"}) · manifest staged!`, "ok");
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
  }

  async function refreshTorrentsData() {
    bindTorrentEventsOnce();
    if (S.appMode) {
      if ($("btnTorRefresh")) $("btnTorRefresh").style.display = "inline-flex";
      if ($("btnTorSyncDry")) $("btnTorSyncDry").style.display = "inline-flex";
      if ($("torDriveVaultOpt")) $("torDriveVaultOpt").style.display = "";
      try {
        S.torrentsData = await apiGet("/api/torrents?limit=100");
      } catch (_) {
        S.torrentsData = (S.boot && S.boot.torrents) || { torrents: [], categories: {} };
      }
    } else {
      S.torrentsData = (S.boot && S.boot.torrents) || null;
      if (!S.torrentsData && window.location.protocol.startsWith("http")) {
        try {
          const r = await fetch("data/torrents.json");
          if (r.ok) S.torrentsData = await r.json();
        } catch (_) {}
      }
      if (!S.torrentsData) S.torrentsData = { torrents: [], categories: {} };
    }
    if ($("tabBadgeTorrents")) {
      const n = ((S.torrentsData && S.torrentsData.torrents) || []).length;
      $("tabBadgeTorrents").textContent = String(n);
      $("tabBadgeTorrents").style.display = n > 0 ? "inline" : "none";
    }
    await refreshTorrentsPlan();
  }

  async function refreshTorrentsPlan() {
    const selVal = ($("torDriveSelect") && $("torDriveSelect").value) || "8000";
    if (S.appMode) {
      try {
        const qs = new URLSearchParams();
        if (selVal !== "vault") qs.set("capacity_gb", selVal);
        if (S.torOverridePct != null) qs.set("pct", String(S.torOverridePct));
        const p = await apiGet(`/api/torrents/plan?${qs.toString()}`);
        const selIds = new Set([...(p.keep || []), ...(p.download || []), ...(p.upgrade || [])].map((x) => x.id));
        p.selected_ids = selIds;
        S.torPlan = p;
      } catch (_) {
        S.torPlan = _clientPlanTorrents(S.torrentsData, Number(selVal) || 8000, S.torOverridePct);
      }
    } else {
      S.torPlan = _clientPlanTorrents(S.torrentsData, Number(selVal) || 8000, S.torOverridePct);
    }
    const pol = (S.torPlan && S.torPlan.policy) || {};
    if ($("torPctOverride") && S.torOverridePct == null) {
      $("torPctOverride").value = String(Math.round(pol.torrent_pct || 0));
      if ($("torPctLabel")) $("torPctLabel").textContent = `Auto (${pol.torrent_pct || 0}%)`;
    }
    renderTorrentsTable();
  }

  function renderTorrentsTable() {
    const plan = S.torPlan;
    const data = S.torrentsData || { torrents: [] };
    if (!plan) return;
    const pol = plan.policy || {};
    const sm = plan.summary || {};
    const selIds = plan.selected_ids || new Set();

    if ($("torKpiBar")) {
      $("torKpiBar").innerHTML = `
        <div class="kpi-card"><div class="kpi-label">Drive Tier Policy</div><div class="kpi-val" style="font-size:14.5px;">${esc(pol.tier_label || "")}</div><div class="kpi-sub">Budget share: <strong>${pol.torrent_pct || 0}%</strong> · 5% safety floor (${esc(pol.headroom_floor_human || "")})</div></div>
        <div class="kpi-card"><div class="kpi-label">Torrent Payload Budget</div><div class="kpi-val">${esc(pol.effective_budget_human || "0 B")}</div><div class="kpi-sub">Planned: <strong>${esc(sm.planned_payload_human || "0 B")}</strong> (${sm.drive_share_pct || 0}% of drive)</div></div>
        <div class="kpi-card"><div class="kpi-label">Kept vs Metadata-Only</div><div class="kpi-val">${sm.selected_payload_count || 0} / ${sm.total_catalog_torrents || 0}</div><div class="kpi-sub">${sm.metadata_only_count || 0} stored as lightweight magnet/.torrent index</div></div>
        <div class="kpi-card"><div class="kpi-label">Max Single Cap &amp; Limit</div><div class="kpi-val" style="font-size:15px;">${esc(pol.max_single_human || "0 B")}</div><div class="kpi-sub">Up to ${pol.max_count || 0} payloads · 15-pt anti-thrash hysteresis</div></div>`;
    }
    if ($("torCatBars")) {
      $("torCatBars").innerHTML = Object.entries(plan.by_category || {}).map(([, cb]) => `
        <div style="padding:7px 9px;border:1px solid var(--border);border-radius:7px;background:var(--bg-elev);">
          <div style="display:flex;justify-content:space-between;gap:6px;">
            <strong>${esc(cb.title)}</strong>
            <span class="chip">${cb.weight_pct}%</span>
          </div>
          <div style="color:var(--text-dim);margin-top:3px;">${cb.planned_count} kept · <strong>${esc(cb.planned_human)}</strong> / ${esc(cb.budget_human)}</div>
        </div>`).join("");
    }

    const fCat = $("torCatFilter") ? $("torCatFilter").value : "";
    const fQ = ($("torSearchInput") && $("torSearchInput").value || "").trim().toLowerCase();
    const rows = (data.torrents || []).filter((t) => {
      if (fCat && t.category !== fCat) return false;
      if (fQ && !`${t.id} ${t.name} ${t.publisher || ""} ${t.notes || ""} ${(t.tags || []).join(" ")}`.toLowerCase().includes(fQ)) return false;
      return true;
    });
    if ($("torShownCount")) $("torShownCount").textContent = String(rows.length);
    if ($("torSummaryLine")) {
      $("torSummaryLine").textContent = `Showing ${rows.length} open torrents · ${sm.selected_payload_count || 0} fit this drive's ${pol.torrent_pct || 0}% adaptive budget`;
    }
    if ($("torTableBody")) {
      $("torTableBody").innerHTML = rows.map((t) => {
        const kept = selIds.has(t.id);
        const badge = kept
          ? `<span class="badge ok">KEEP PAYLOAD</span>`
          : `<span class="badge">METADATA ONLY</span>`;
        const link = t.magnet_uri || t.torrent_url || t.webseed_url || "";
        const linkHtml = link
          ? (link.startsWith("magnet:")
              ? `<button class="btn btn-sm tor-copy-link" data-link="${esc(link)}">Copy Magnet</button>`
              : `<a class="btn btn-sm" href="${esc(link)}" target="_blank" rel="noopener">Open ↗</a>`)
          : "—";
        return `
          <tr>
            <td><strong>#${t.global_rank || "?"}</strong></td>
            <td>${badge}</td>
            <td>
              <div style="font-weight:600;">${esc(t.name)}</div>
              <div style="font-size:11px;color:var(--text-dim);">${esc(t.publisher || "")} · ${esc(t.license || "")}</div>
            </td>
            <td><span class="chip">${esc(t.category_title || t.category)}</span></td>
            <td><strong>${Number(t.score || 0).toFixed(1)}</strong></td>
            <td>${esc(t.size_human || "")}</td>
            <td>${(t.seeders || 0).toLocaleString()}</td>
            <td>${linkHtml}</td>
          </tr>`;
      }).join("");
      $("torTableBody").querySelectorAll(".tor-copy-link").forEach((b) => {
        b.onclick = () => copyText(b.dataset.link || "", "Copied magnet link to clipboard!");
      });
    }
  }

  // ==================== OFFLINE LAN SHARING, USERS, DEVICES & RBAC ====================

  const NET_DEFAULT_ANSWERS = {
    topology: "existing_router",
    access_mode: "strict_accounts",
    enabled_groups: ["admins", "adults", "kids", "field_medic", "workshop_ops", "guests"],
    kids_quiet_hours: "21:00-07:00",
    guest_pass_ttl_hours: 24,
    onboarding_mode: "qr_pending_approval",
    tls_mode: "caddy_8443",
    shared_services: ["kiwix_proxy", "vector_db", "ai_chat", "voice_stt_tts", "mcp_http", "apk_downloads"],
    host_only_destructive: true,
    compute_profile: "conservative",
    startup_mode: "manual_launcher",
    hostname: "okv.local",
    http_port: 8765,
    https_port: 8443,
  };

  function _clientEvalLanWizard(schema, answers) {
    const baseSteps = (schema && schema.questions) || [];
    const ans = Object.assign({}, NET_DEFAULT_ANSWERS, answers || {});
    const warnings = [];
    const recs = [];
    if (ans.topology === "pc_hotspot") recs.push("PC Hotspot selected: turn on Windows Mobile Hotspot / Linux AP / macOS Internet Sharing and leave internet unplugged for true air-gap.");
    if (ans.access_mode === "strict_plus_kiosk") recs.push("Read-Only Kiosk exposes Search + proxied Kiwix + approved reference packs only; AI, voice, SQL, exports & admin stay blocked.");
    if (ans.tls_mode === "plain_http_only" && (ans.shared_services || []).includes("voice_stt_tts")) {
      warnings.push("Plain HTTP blocks phone microphone access (Whisper STT) in mobile browsers. Switch Step 5 to Caddy HTTPS (:8443).");
    }
    if (ans.tls_mode === "caddy_443") warnings.push("Port 443 requires Administrator/root rights. Port 8443 works unprivileged on Windows, macOS & Linux.");
    if (!ans.host_only_destructive) warnings.push("Remote Admin destructive routes unlocked — only use over HTTPS on a trusted private subnet.");
    const steps = baseSteps.map((st) => {
      const copy = Object.assign({}, st, { value: ans[st.id] !== undefined ? ans[st.id] : st.value });
      if (st.id === "onboarding_mode" && ans.access_mode === "manual_only") {
        copy.options = [{ value: "admin_issued_only", label: "Admin-Issued Accounts Only", badge: "Lockdown Active", desc: "Maximum Lockdown disables self-pairing; Admins issue accounts directly." }];
        copy.value = "admin_issued_only";
      }
      if (st.id === "enabled_groups") {
        const gs = ans.enabled_groups || [];
        const f = [];
        if (gs.includes("kids")) {
          f.push({ id: "kids_quiet_hours", label: "Kids quiet hours", input: "single_buttons", value: ans.kids_quiet_hours || "21:00-07:00", options: [{ value: "21:00-07:00", label: "9 PM – 7 AM" }, { value: "20:00-06:30", label: "8 PM – 6:30 AM" }, { value: "none", label: "No quiet hours" }] });
        }
        if (gs.includes("guests")) {
          f.push({ id: "guest_pass_ttl_hours", label: "Default guest pass duration", input: "single_buttons", value: Number(ans.guest_pass_ttl_hours || 24), options: [{ value: 4, label: "4 hours" }, { value: 24, label: "24 hours" }, { value: 168, label: "7 days" }] });
        }
        copy.follow_ups = f;
      }
      if (st.id === "shared_services") {
        copy.follow_ups = [{ id: "host_only_destructive", label: "Destructive routes (clean, DB remove, installer, firewall, config)", input: "single_buttons", value: !!ans.host_only_destructive, options: [{ value: true, label: "Host Console (127.0.0.1) Only (Recommended)" }, { value: false, label: "Allow Admins Over HTTPS LAN" }] }];
      }
      return copy;
    });
    const httpsP = ans.tls_mode === "caddy_443" ? 443 : 8443;
    const caddyHosts = httpsP === 443 ? `https://${ans.hostname || "okv.local"}, https://192.168.1.50` : `https://${ans.hostname || "okv.local"}:${httpsP}, https://192.168.1.50:${httpsP}`;
    const caddy = `# OKV Caddy HTTPS Reverse Proxy\n{\n  local_certs\n  auto_https disable_redirects\n}\n${caddyHosts} {\n  tls internal\n  reverse_proxy 127.0.0.1:8765 {\n    header_up X-Forwarded-Proto https\n    header_up X-Forwarded-For {remote_host}\n    flush_interval -1\n  }\n}`;
    const ports = ans.tls_mode === "plain_http_only" ? [8765] : [httpsP, 8765];
    const fw = [
      "# Windows PowerShell (Private network only)",
      ...ports.map((p) => `New-NetFirewallRule -DisplayName "OKV LAN (${p})" -Direction Inbound -Action Allow -Protocol TCP -LocalPort ${p} -Profile Private`),
      "",
      "# Linux UFW (RFC1918 local subnets only)",
      ...ports.map((p) => `sudo ufw allow from 192.168.0.0/16 to any port ${p} proto tcp`),
    ].join("\n");
    return { steps, warnings, recommendations: recs, caddyfile: caddy, firewall: fw, computed_config: ans };
  }

  function bindNetworkEventsOnce() {
    if (S._netBound) return;
    S._netBound = true;
    document.querySelectorAll(".net-subtab").forEach((btn) => {
      btn.onclick = () => {
        const sub = btn.dataset.netSub;
        document.querySelectorAll(".net-subtab").forEach((b) => b.classList.toggle("btn-primary", b.dataset.netSub === sub));
        document.querySelectorAll(".net-pane").forEach((p) => { p.style.display = p.id === `netPane-${sub}` ? "block" : "none"; });
        if (sub === "wizard") renderNetworkWizard();
        if (sub === "audit" && S.appMode) refreshNetAudit();
      };
    });
    if ($("btnNetCopyCli")) {
      $("btnNetCopyCli").onclick = () => {
        const lines = ((S.netSchema && S.netSchema.cli_examples) || [
          "okv network setup --vault D:\\OfflineKnowledgeVault",
          "okv network serve --vault D:\\OfflineKnowledgeVault",
        ]).join("\n");
        copyText(lines, "Copied LAN CLI commands!");
      };
    }
    if ($("btnNetGenJoinCard")) {
      $("btnNetGenJoinCard").onclick = async () => {
        try {
          const r = await apiGet("/api/lan/join-card");
          if ($("netQrBox")) $("netQrBox").innerHTML = `<div style="display:inline-block;padding:10px;background:#fff;border-radius:10px;">${r.qr_svg || ""}</div><div style="font-size:11.5px;color:var(--text-dim);margin-top:6px;">${esc(r.join_url || "")}</div>`;
          toast("QR Join Card generated (PDF/SVG/PNG saved under <vault>/lan/)!", "ok");
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnNetLockdown")) {
      $("btnNetLockdown").onclick = async () => {
        if (!confirm("Emergency Lockdown: revoke ALL sessions, pause active devices, and disable kiosk mode?")) return;
        try {
          const r = await apiPost("/api/lan/lockdown", {});
          toast(r.message || "Lockdown complete!", "ok");
          refreshNetworkData();
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnNetWizCopyFw")) {
      $("btnNetWizCopyFw").onclick = () => copyText(($("netWizFwPre") && $("netWizFwPre").textContent) || "", "Copied firewall script!");
    }
    if ($("btnNetWizCopyCaddy")) {
      $("btnNetWizCopyCaddy").onclick = () => copyText(($("netWizCaddyPre") && $("netWizCaddyPre").textContent) || "", "Copied Caddyfile!");
    }
    if ($("btnNetWizApply")) {
      $("btnNetWizApply").onclick = async () => {
        try {
          const payload = { answers: S.netAnswers || NET_DEFAULT_ANSWERS };
          const au = ($("netWizAdminUser") && $("netWizAdminUser").value.trim()) || "";
          const ap = ($("netWizAdminPass") && $("netWizAdminPass").value) || "";
          if (au && ap) { payload.admin_username = au; payload.admin_password = ap; }
          const r = await apiPost("/api/lan/setup/apply", payload);
          const rec = r.admin_created && r.admin_created.recovery_code ? `<div style="margin-top:6px;color:#fde68a;">Admin Recovery Code (save offline!): <code>${esc(r.admin_created.recovery_code)}</code></div>` : "";
          if ($("netWizResult")) $("netWizResult").innerHTML = `<div class="badge ok">Saved!</div> Config: <code>${esc(r.config_path)}</code> · Launchers, Caddyfile, firewall scripts &amp; QR Join Card written!${rec}`;
          toast("LAN sharing setup saved & launchers generated!", "ok");
          refreshNetworkData();
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnNetAddUser")) {
      $("btnNetAddUser").onclick = async () => {
        if (!S.appMode) { toast("Start the local OKV app (`okv serve`) to create live users.", "err"); return; }
        try {
          const r = await apiPost("/api/lan/users", {
            action: "create",
            username: $("netNewUser").value.trim(),
            display_name: $("netNewDisp").value.trim(),
            password: $("netNewPass").value,
            groups: [$("netNewGroup").value],
          });
          if ($("netUserCreatedMsg")) $("netUserCreatedMsg").innerHTML = `Created <strong>${esc(r.user.username)}</strong> · One-time recovery code: <code>${esc(r.user.recovery_code)}</code>`;
          $("netNewUser").value = ""; $("netNewDisp").value = ""; $("netNewPass").value = "";
          refreshNetIdentities();
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnNetInvAuto")) {
      $("btnNetInvAuto").onclick = () => {
        const b = $("btnNetInvAuto");
        const next = b.dataset.auto === "1" ? "0" : "1";
        b.dataset.auto = next;
        b.textContent = next === "1" ? "Approval: Auto-Approve Invite" : "Approval: Manual Queue";
        b.classList.toggle("btn-success", next === "1");
      };
    }
    if ($("btnNetCreateInv")) {
      $("btnNetCreateInv").onclick = async () => {
        if (!S.appMode) { toast("Start the local OKV app (`okv serve`) to generate live pairing QR codes.", "err"); return; }
        try {
          const r = await apiPost("/api/lan/invites", {
            label: $("netInvLabel").value.trim() || "Household Device",
            group_id: $("netInvGroup").value,
            ttl_minutes: Number($("netInvTtl").value || 60),
            auto_approve: $("btnNetInvAuto").dataset.auto === "1",
          });
          const inv = r.invite;
          if ($("netInvOut")) {
            $("netInvOut").innerHTML = `
              <div style="padding:8px;background:#fff;border-radius:10px;">${inv.qr_svg || ""}</div>
              <div style="font-size:12.5px;">
                <div><strong>Pairing PIN:</strong> <code style="font-size:18px;letter-spacing:2px;">${esc(inv.pin)}</code></div>
                <div style="margin-top:4px;">Group: <span class="chip">${esc(inv.group_id)}</span> · Auto-approve: <strong>${inv.auto_approve ? "YES" : "NO (manual queue)"}</strong></div>
                <div style="margin-top:4px;color:var(--text-dim);">Expires: ${esc(inv.expires_at)}</div>
                <div style="margin-top:6px;"><button class="btn btn-sm" id="btnCopyInvUrl" type="button">Copy Join URL</button></div>
              </div>`;
            if ($("btnCopyInvUrl")) $("btnCopyInvUrl").onclick = () => copyText(inv.join_url || "", "Copied pairing URL!");
          }
          toast("QR pairing invite created!", "ok");
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnNetReloadAudit")) $("btnNetReloadAudit").onclick = refreshNetAudit;
    if ($("btnNetRevokeSessions")) {
      $("btnNetRevokeSessions").onclick = async () => {
        if (!S.appMode) return;
        try {
          const r = await apiPost("/api/lan/sessions/revoke-all", {});
          toast(`Revoked ${r.revoked_sessions} active session(s).`, "ok");
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnNetExportBackup")) {
      $("btnNetExportBackup").onclick = async () => {
        if (!S.appMode) return;
        try {
          const pw = $("netBackupPass").value;
          const r = await apiPost("/api/lan/backup/export", { passphrase: pw });
          const blob = new Blob([JSON.stringify(r.backup, null, 2)], { type: "application/json" });
          downloadBlob(blob, "okv-access-backup.enc.json");
          if ($("netBackupMsg")) $("netBackupMsg").textContent = "Encrypted backup downloaded (remember your passphrase — it cannot be recovered).";
          toast("Encrypted access backup downloaded!", "ok");
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
  }

  async function refreshNetworkData() {
    bindNetworkEventsOnce();
    if (!S.netAnswers) S.netAnswers = Object.assign({}, NET_DEFAULT_ANSWERS);
    S.netSchema = (S.boot && S.boot.network) || null;
    if (!S.netSchema && !S.appMode && window.location.protocol.startsWith("http")) {
      try {
        const r = await fetch("data/network.json");
        if (r.ok) S.netSchema = await r.json();
      } catch (_) {}
    }
    if (S.appMode) {
      if ($("netPagesBanner")) $("netPagesBanner").style.display = "none";
      ["btnNetLockdown", "btnNetGenJoinCard", "lnkNetPdfCard", "lnkNetSvgCard", "lnkNetRootCa", "btnNetWizApply", "netWizAdminBox"].forEach((id) => {
        if ($(id)) $(id).style.display = id === "netWizAdminBox" ? "flex" : "inline-flex";
      });
      try {
        const st = await apiGet("/api/lan/status");
        S.netStatus = st;
        if (st.config) S.netAnswers = Object.assign({}, NET_DEFAULT_ANSWERS, st.config);
        if ($("tabBadgeNetwork")) {
          const pend = (st.counts && st.counts.devices_pending) || 0;
          $("tabBadgeNetwork").textContent = pend > 0 ? `${pend} pending` : "LAN";
          $("tabBadgeNetwork").className = pend > 0 ? "badge warn" : "badge ok";
          $("tabBadgeNetwork").style.display = "inline";
        }
        renderNetOverview(st);
        await refreshNetIdentities();
      } catch (ex) {
        renderNetOverview(null);
      }
      if (!S.netSchema) {
        try {
          const [g, p, q] = await Promise.all([apiGet("/api/lan/groups"), apiGet("/api/lan/profiles"), apiGet("/api/lan/setup/questions")]);
          S.netSchema = { groups: g.groups, profiles: p.profiles, questions: q.steps, port_map: [], bundled_tools: [], cli_examples: [] };
        } catch (_) {}
      }
    } else {
      if ($("netPagesBanner")) $("netPagesBanner").style.display = "block";
      if ($("netUserCreateCard")) $("netUserCreateCard").style.display = "none";
      if ($("netPairCreateCard")) $("netPairCreateCard").style.display = "none";
      if ($("netBackupCard")) $("netBackupCard").style.display = "none";
      renderNetOverview(null);
    }
    renderNetMatrix();
    renderNetworkWizard();
  }

  function renderNetOverview(st) {
    const schema = S.netSchema || {};
    if ($("netKpiBar")) {
      if (st) {
        const c = st.counts || {};
        const q = st.ai_queue || {};
        $("netKpiBar").innerHTML = `
          <div class="kpi-card"><div class="kpi-label">LAN Mode / IP</div><div class="kpi-val" style="font-size:15px;">${esc(st.primary_ip || "Local Only")}</div><div class="kpi-sub">${st.lan_mode ? "LAN active (RBAC enforced)" : "Loopback safe default"}</div></div>
          <div class="kpi-card"><div class="kpi-label">TLS &amp; Ports</div><div class="kpi-val" style="font-size:15px;">:${st.config.https_port || 8443} / :${st.config.http_port || 8765}</div><div class="kpi-sub">${esc(st.config.tls_mode || "caddy_8443")} · Kiosk ${st.config.kiosk_mode ? "ON" : "OFF"}</div></div>
          <div class="kpi-card"><div class="kpi-label">Users &amp; Groups</div><div class="kpi-val">${c.users || 0} / ${c.groups || 0}</div><div class="kpi-sub">${st.has_admin ? "Admin active" : "Create Admin in Wizard"}</div></div>
          <div class="kpi-card"><div class="kpi-label">Devices &amp; AI Queue</div><div class="kpi-val">${c.devices_active || 0} active · ${c.devices_pending || 0} pend</div><div class="kpi-sub">AI queue: ${q.active || 0}/${q.max_concurrent || 1} running (${q.queued || 0} waiting)</div></div>`;
      } else {
        $("netKpiBar").innerHTML = `
          <div class="kpi-card"><div class="kpi-label">Security Default</div><div class="kpi-val" style="font-size:15px;">Strict Auth</div><div class="kpi-sub">scrypt · HttpOnly cookie · CSRF · Bearer</div></div>
          <div class="kpi-card"><div class="kpi-label">Local HTTPS</div><div class="kpi-val" style="font-size:15px;">Caddy :8443</div><div class="kpi-sub">Enables phone mic (Whisper STT)</div></div>
          <div class="kpi-card"><div class="kpi-label">Built-In Groups</div><div class="kpi-val">${(schema.groups || []).length || 6}</div><div class="kpi-sub">Admins, Adults, Kids, Medic, Trades, Guests</div></div>
          <div class="kpi-card"><div class="kpi-label">Setup Wizard</div><div class="kpi-val" style="font-size:15px;">8 Adaptive Steps</div><div class="kpi-sub">Interactive buttons adapt to every choice</div></div>`;
      }
    }
    const pm = (schema.port_map && schema.port_map.length) ? schema.port_map : [
      { service: "OKV HTTPS Gateway (Caddy)", port: 8443, bind: "0.0.0.0 (LAN)", auth: "RBAC + Local Root CA" },
      { service: "OKV HTTP App / Fallback", port: 8765, bind: "127.0.0.1 / --lan", auth: "Strict login/pairing" },
      { service: "kiwix-serve (ZIM Library)", port: 8080, bind: "127.0.0.1 ONLY", auth: "Proxied via /kiwix/*" },
      { service: "llama-server (Local AI)", port: 8088, bind: "127.0.0.1 ONLY", auth: "Proxied via /api/ai/chat + Queue" },
      { service: "Scoped HTTP MCP Bridge", port: 8765, bind: "/api/mcp", auth: "Bearer token scope" },
    ];
    if ($("netPortMapBody")) {
      $("netPortMapBody").innerHTML = pm.map((r) => `<tr><td><strong>${esc(r.service)}</strong></td><td><code>${esc(String(r.port))}</code></td><td><code>${esc(r.bind)}</code></td><td>${esc(r.auth)}</td></tr>`).join("");
    }
    if ($("netJoinPreview")) {
      $("netJoinPreview").innerHTML = st
        ? `Host URL: <code>${esc((st.config.tls_mode === "plain_http_only" ? "http" : "https") + "://" + (st.primary_ip || "192.168.1.50") + ":" + (st.config.tls_mode === "plain_http_only" ? st.config.http_port : st.config.https_port))}</code>`
        : "Run <code>okv network setup</code> on a connected host PC to generate QR Join Cards, Caddyfile &amp; reviewable firewall scripts.";
    }
    if ($("netBundledTools")) {
      const tools = schema.bundled_tools || [];
      $("netBundledTools").innerHTML = tools.map((t) => `<div style="padding:6px 8px;border:1px solid var(--border);border-radius:6px;background:var(--bg-elev);"><strong>${esc(t.name)}</strong> <span class="chip">${esc(t.id)}</span><div style="color:var(--text-dim);">${esc(t.purpose)}</div></div>`).join("");
    }
  }

  async function renderNetworkWizard() {
    let ev = _clientEvalLanWizard(S.netSchema, S.netAnswers);
    if (S.appMode) {
      try {
        const srv = await apiPost("/api/lan/setup/questions", S.netAnswers || {});
        const cad = await apiGet("/api/lan/caddyfile");
        const fw = await apiGet("/api/lan/firewall");
        ev = { steps: srv.steps, warnings: srv.warnings || [], recommendations: srv.recommendations || [], caddyfile: cad.caddyfile || ev.caddyfile, firewall: (fw.windows_ps1 || "") + "\n" + (fw.linux_ufw_sh || "") };
      } catch (_) {}
    }
    if ($("netWizAlerts")) {
      const parts = [];
      (ev.warnings || []).forEach((w) => parts.push(`<div class="card" style="padding:8px 12px;margin-bottom:6px;border-color:rgba(251,191,36,.5);color:#fde68a;font-size:12.5px;">⚠ ${esc(w)}</div>`));
      (ev.recommendations || []).forEach((r) => parts.push(`<div class="card" style="padding:8px 12px;margin-bottom:6px;border-color:rgba(52,211,153,.4);color:#6ee7b7;font-size:12.5px;">✓ ${esc(r)}</div>`));
      $("netWizAlerts").innerHTML = parts.join("");
    }
    if ($("netWizSteps")) {
      $("netWizSteps").innerHTML = (ev.steps || []).map((st) => {
        const isMulti = st.input === "multi_buttons";
        const curVal = st.value;
        const optHtml = (st.options || []).map((o) => {
          const active = isMulti ? Array.isArray(curVal) && curVal.includes(o.value) : String(curVal) === String(o.value);
          return `<button type="button" class="btn btn-sm net-wiz-opt ${active ? "btn-primary" : ""}" data-step-id="${esc(st.id)}" data-multi="${isMulti ? "1" : "0"}" data-locked="${o.locked ? "1" : "0"}" data-val="${esc(String(o.value))}" style="text-align:left;height:auto;padding:9px 11px;display:flex;flex-direction:column;align-items:flex-start;gap:2px;">
            <span><strong>${esc(o.label)}</strong>${o.badge ? ` <span class="chip" style="font-size:10px;">${esc(o.badge)}</span>` : ""}</span>
            <small style="opacity:.82;font-weight:400;white-space:normal;">${esc(o.desc || "")}</small>
          </button>`;
        }).join("");
        const followHtml = (st.follow_ups || []).map((fu) => {
          if (!fu.options) return `<div style="margin-top:8px;font-size:12px;color:var(--text-dim);">↳ <strong>${esc(fu.label)}:</strong> <code>${esc(String(fu.value || ""))}</code> — ${esc(fu.info || "")}</div>`;
          const fb = fu.options.map((fo) => {
            const act = String(fu.value) === String(fo.value);
            return `<button type="button" class="btn btn-sm net-wiz-fu ${act ? "btn-success" : ""}" data-fu-id="${esc(fu.id)}" data-fu-val="${esc(String(fo.value))}">${esc(fo.label)}</button>`;
          }).join(" ");
          return `<div style="margin-top:10px;padding-top:8px;border-top:1px dashed var(--border);font-size:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;"><strong>↳ ${esc(fu.label)}:</strong> ${fb}</div>`;
        }).join("");
        return `<div class="card">
          <div style="font-size:11px;color:var(--accent);font-weight:700;text-transform:uppercase;letter-spacing:.04em;">Step ${st.step} of 8</div>
          <h4 style="margin:2px 0 3px;font-size:15px;">${esc(st.title)}</h4>
          <p style="margin:0 0 10px;font-size:12.2px;color:var(--text-dim);">${esc(st.subtitle || "")}</p>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px;">${optHtml}</div>
          ${followHtml}
        </div>`;
      }).join("");
      $("netWizSteps").querySelectorAll(".net-wiz-opt").forEach((b) => {
        b.onclick = () => {
          const id = b.dataset.stepId;
          const val = b.dataset.val;
          if (b.dataset.locked === "1") return;
          if (b.dataset.multi === "1") {
            const cur = Array.isArray(S.netAnswers[id]) ? [...S.netAnswers[id]] : [];
            const idx = cur.indexOf(val);
            if (idx >= 0) cur.splice(idx, 1); else cur.push(val);
            if (id === "enabled_groups" && !cur.includes("admins")) cur.unshift("admins");
            S.netAnswers[id] = cur;
          } else {
            S.netAnswers[id] = val;
          }
          renderNetworkWizard();
        };
      });
      $("netWizSteps").querySelectorAll(".net-wiz-fu").forEach((b) => {
        b.onclick = () => {
          const id = b.dataset.fuId;
          let val = b.dataset.fuVal;
          if (val === "true") val = true;
          else if (val === "false") val = false;
          else if (/^\d+$/.test(val)) val = Number(val);
          S.netAnswers[id] = val;
          renderNetworkWizard();
        };
      });
    }
    if ($("netWizCaddyPre")) $("netWizCaddyPre").textContent = ev.caddyfile || "";
    if ($("netWizFwPre")) $("netWizFwPre").textContent = ev.firewall || "";
  }

  async function refreshNetIdentities() {
    if (!S.appMode) return;
    try {
      const [uRes, dRes] = await Promise.all([apiGet("/api/lan/users"), apiGet("/api/lan/devices")]);
      if ($("netUsersBody")) {
        $("netUsersBody").innerHTML = (uRes.users || []).map((u) => `<tr>
          <td><strong>${esc(u.username)}</strong></td>
          <td>${esc(u.display_name)}</td>
          <td><span class="badge ${u.status === "active" ? "ok" : "warn"}">${esc(u.status)}</span></td>
          <td>${(u.groups || []).map((g) => `<span class="chip">${esc(g)}</span>`).join(" ")}</td>
          <td><code>${esc(u.effective_profile_id)}</code></td>
          <td>${esc(u.last_login || "—")}</td>
          <td><button class="btn btn-sm net-user-toggle" data-uid="${esc(u.id)}" data-st="${u.status === "active" ? "suspended" : "active"}">${u.status === "active" ? "Suspend" : "Restore"}</button></td>
        </tr>`).join("") || `<tr><td colspan="7" style="color:var(--text-muted);">No users created yet. Create an Admin account above or in the Setup Wizard.</td></tr>`;
        $("netUsersBody").querySelectorAll(".net-user-toggle").forEach((b) => {
          b.onclick = async () => {
            try { await apiPost("/api/lan/users", { action: "update", user_id: b.dataset.uid, status: b.dataset.st }); refreshNetIdentities(); }
            catch (ex) { toast(ex.message, "err"); }
          };
        });
      }
      if ($("netDevicesBody")) {
        $("netDevicesBody").innerHTML = (dRes.devices || []).map((d) => `<tr>
          <td><span class="badge ${d.status === "active" ? "ok" : (d.status === "pending_approval" ? "warn" : "")}">${esc(d.status)}</span></td>
          <td><strong>${esc(d.name)}</strong><div style="font-size:11px;color:var(--text-dim);">${esc(d.device_type)} ${esc(d.os_name || "")}</div></td>
          <td><span class="chip">${esc(d.group_id)}</span></td>
          <td><code>${esc(d.last_ip || "—")}</code></td>
          <td><code>${esc(d.token_prefix || "—")}…</code></td>
          <td>${d.request_count || 0}</td>
          <td>${esc(d.last_seen || "—")}</td>
          <td style="display:flex;gap:4px;flex-wrap:wrap;">
            ${d.status !== "active" ? `<button class="btn btn-sm btn-success net-dev-act" data-id="${esc(d.id)}" data-st="active">Approve</button>` : `<button class="btn btn-sm net-dev-act" data-id="${esc(d.id)}" data-st="paused">Pause</button>`}
            <button class="btn btn-sm btn-danger net-dev-act" data-id="${esc(d.id)}" data-st="revoked">Revoke</button>
          </td>
        </tr>`).join("") || `<tr><td colspan="8" style="color:var(--text-muted);">No devices paired yet. Generate a QR invite above to onboard a phone, tablet, or laptop.</td></tr>`;
        $("netDevicesBody").querySelectorAll(".net-dev-act").forEach((b) => {
          b.onclick = async () => {
            try { await apiPost("/api/lan/devices/status", { device_id: b.dataset.id, status: b.dataset.st }); refreshNetIdentities(); refreshNetworkData(); }
            catch (ex) { toast(ex.message, "err"); }
          };
        });
      }
    } catch (_) {}
  }

  function renderNetMatrix() {
    const schema = S.netSchema || {};
    if ($("netGroupsBody")) {
      $("netGroupsBody").innerHTML = (schema.groups || []).map((g) => `<tr><td><strong>${esc(g.name)}</strong> <span class="chip">${esc(g.id)}</span></td><td><code>${esc(g.profile_id)}</code></td><td>${esc(g.description || "")}</td></tr>`).join("");
    }
    if ($("netProfilesBody")) {
      const yn = (v) => v ? `<span class="badge ok">YES</span>` : `<span class="badge">NO</span>`;
      $("netProfilesBody").innerHTML = (schema.profiles || []).map((p) => `<tr>
        <td><strong>${esc(p.name)}</strong><div style="font-size:11px;color:var(--text-dim);"><code>${esc(p.id)}</code></div></td>
        <td><span class="chip">${esc(p.content_rating)}</span></td>
        <td><code>${esc(p.db_access)}</code></td>
        <td><code>${esc(p.model_track)}</code></td>
        <td>${yn(p.allow_kiwix)}</td>
        <td>${yn(p.allow_voice)}</td>
        <td>${yn(p.allow_image_gen)}</td>
        <td>${yn(p.allow_exports)}</td>
        <td><code>${esc(p.mcp_scope)}</code></td>
        <td>${p.ai_daily_quota || 0}/day</td>
      </tr>`).join("");
    }
  }

  async function refreshNetAudit() {
    if (!S.appMode) return;
    try {
      const r = await apiGet("/api/lan/audit?limit=100");
      if ($("netAuditBody")) {
        $("netAuditBody").innerHTML = (r.events || []).map((e) => `<tr>
          <td style="font-size:11.5px;"><code>${esc(e.ts)}</code></td>
          <td><span class="badge ${e.outcome === "ok" ? "ok" : "warn"}">${esc(e.outcome)}</span></td>
          <td><code>${esc(e.event)}</code></td>
          <td>${esc(e.actor_user || e.actor_device || "—")}</td>
          <td><code>${esc(e.client_ip || "—")}</code></td>
          <td style="font-size:12px;">${esc(e.detail || "")}</td>
        </tr>`).join("") || `<tr><td colspan="6" style="color:var(--text-muted);">No security events recorded yet.</td></tr>`;
      }
    } catch (_) {}
  }

  // -------------------- Filters & Search --------------------

  function populateFilters() {
    const cats = S.boot.categories || {};
    const countBy = (fn) => {
      const m = new Map();
      S.allItems.forEach((it) => {
        const k = fn(it);
        if (k) m.set(k, (m.get(k) || 0) + 1);
      });
      return [...m.entries()].sort((a, b) => b[1] - a[1]);
    };
    const fill = (id, defLabel, entries, labelFn) => {
      const sel = $(id);
      sel.innerHTML = `<option value="">${esc(defLabel)}</option>` + entries.map(([k, c]) => `<option value="${esc(k)}">${esc(labelFn ? labelFn(k) : k)} (${c})</option>`).join("");
    };
    fill("fCategory", "All Categories", countBy((i) => i.category), (k) => cats[k] || k);
    fill("wizCatFilter", "All categories", countBy((i) => i.category), (k) => cats[k] || k);
    fill("fFormat", "All Formats", countBy((i) => i.format_norm));
    fill("fLicense", "All Licenses", countBy((i) => i.license_family));
    fill("fCadence", "All Cadences", countBy((i) => i.cadence_bucket));
  }

  function currentFilterParams() {
    return {
      q: $("qInput").value.trim(),
      category: $("fCategory").value,
      tier: $("fTier").value,
      format: $("fFormat").value,
      license: $("fLicense").value,
      cadence: $("fCadence").value,
      max_gb: $("fMaxGb").value,
      sort: $("fSort").value,
      downloadable_only: $("fDownloadable").checked ? "1" : "",
      local_only: $("fLocalOnly").checked ? "1" : "",
      mode: S.appMode ? $("searchModeSelect").value : "static",
    };
  }

  async function runSearch() {
    const p = currentFilterParams();
    $("qClear").classList.toggle("show", p.q.length > 0);
    let items = [];
    let modeLabel = "browser-fallback";
    let localDocs = [];

    if (S.appMode) {
      const qs = new URLSearchParams();
      Object.entries(p).forEach(([k, v]) => { if (v) qs.set(k, v); });
      qs.set("limit", "1000");
      try {
        const res = await apiGet(`/api/search?${qs.toString()}`);
        items = res.items || [];
        modeLabel = res.mode || "sqlite-fts5";
        localDocs = res.local_documents || [];
      } catch (ex) {
        toast(`Search error: ${ex.message}`, "err");
        return;
      }
    } else {
      const terms = p.q ? p.q.toLowerCase().split(/\s+/).filter(Boolean) : [];
      items = S.allItems
        .map((it) => {
          if (p.category && it.category !== p.category) return null;
          if (p.tier && !(it.tiers || []).includes(Number(p.tier))) return null;
          if (p.format && it.format_norm !== p.format) return null;
          if (p.license && it.license_family !== p.license) return null;
          if (p.cadence && it.cadence_bucket !== p.cadence) return null;
          if (p.downloadable_only && !it.is_downloadable) return null;
          if (p.max_gb && (it.effective_bytes == null || it.effective_bytes > Number(p.max_gb) * 1e9)) return null;
          let score = 0;
          if (terms.length) {
            const hayName = (it.name || "").toLowerCase();
            const hayId = (it.id || "").toLowerCase();
            const hayMeta = `${it.category_title} ${it.publisher} ${it.format} ${it.license} ${it.notes} ${(it.tags || []).join(" ")}`.toLowerCase();
            const hayUrls = (it.links || []).map((l) => l.url.toLowerCase()).join(" ");
            for (const tm of terms) {
              let h = 0;
              if (hayId.includes(tm)) h += 12;
              if (hayName.includes(tm)) h += 10;
              if (hayMeta.includes(tm)) h += 4;
              if (hayUrls.includes(tm)) h += 1.5;
              if (!h) return null;
              score += h;
            }
          }
          return { it, score };
        })
        .filter(Boolean);

      if (p.sort === "name") items.sort((a, b) => a.it.name.localeCompare(b.it.name));
      else if (p.sort === "size_asc") items.sort((a, b) => (a.it.effective_bytes ?? 1e18) - (b.it.effective_bytes ?? 1e18));
      else if (p.sort === "size_desc") items.sort((a, b) => (b.it.effective_bytes ?? -1) - (a.it.effective_bytes ?? -1));
      else if (p.sort === "newest") items.sort((a, b) => (a.it.age_days ?? 1e9) - (b.it.age_days ?? 1e9));
      else if (p.sort === "fastest") items.sort((a, b) => (a.it.avg_update_days ?? 1e9) - (b.it.avg_update_days ?? 1e9));
      else if (p.sort === "due") items.sort((a, b) => (b.it.cycle_pct ?? -1) - (a.it.cycle_pct ?? -1));
      else items.sort((a, b) => b.score - a.score || a.it.category.localeCompare(b.it.category) || a.it.name.localeCompare(b.it.name));

      items = items.map((x) => x.it);
    }

    S.filteredItems = items;
    $("tabCountSearch").textContent = String(items.length);
    const totalB = items.reduce((acc, i) => acc + (i.effective_bytes || 0), 0);
    const totalLinks = items.reduce((acc, i) => acc + ((i.links && i.links.length) || (i.url ? 1 : 0)), 0);
    $("resultsSummary").textContent = `${items.length} item${items.length === 1 ? "" : "s"} · ${humanBytes(totalB)} · ${totalLinks} links (${modeLabel})`;

    // Local indexed docs
    const docBox = $("localDocHits");
    if (localDocs.length) {
      docBox.style.display = "block";
      docBox.innerHTML =
        `<strong style="font-size:13px;">Local Vault Document Matches (${localDocs.length}):</strong>` +
        `<div style="display:flex;flex-direction:column;gap:6px;margin-top:8px;">` +
        localDocs
          .slice(0, 8)
          .map(
            (d) =>
              `<div style="font-size:12px;padding:6px 8px;background:var(--bg-elev);border:1px solid var(--border);border-radius:6px;">` +
              `<code>${esc(d.rel_path)}</code> <span class="chip">${esc(d.doc_type)}</span> ` +
              `<span style="color:var(--text-dim);margin-left:6px;">${esc(d.snippet || d.excerpt || "")}</span></div>`
          )
          .join("") +
        `</div>`;
    } else {
      docBox.style.display = "none";
    }

    renderResultsGrid(items);
  }

  function renderSearchKpis() {
    const ms = S.boot.metrics_summary || {};
    const totalLinks = S.allItems.reduce((a, i) => a + ((i.links && i.links.length) || 1), 0);
    const avgObs = ms.observed_avg_days != null ? `${ms.observed_avg_days} d` : "—";
    const aiCount = S.allItems.filter((i) => i.category === "ai").length;
    $("searchKpis").innerHTML = `
      <div class="kpi"><div class="kpi-label">Tracked Sources</div><div class="kpi-value">${S.allItems.length}</div><div class="kpi-sub">${ms.live_ok ?? "—"} live verified · ${ms.live_error ?? 0} errors</div></div>
      <div class="kpi"><div class="kpi-label">Avg Update Interval</div><div class="kpi-value">${esc(avgObs)}</div><div class="kpi-sub">Observed mean across ${ms.observed_count ?? 0} repos</div></div>
      <div class="kpi"><div class="kpi-label">Extracted Links</div><div class="kpi-value">${totalLinks.toLocaleString()}</div><div class="kpi-sub">URLs, checksums, metalinks, torrents</div></div>
      <div class="kpi"><div class="kpi-label">Offline AI &amp; Runtimes</div><div class="kpi-value">${aiCount} models</div><div class="kpi-sub">Fits 2 GB → 4 TB (Win / macOS / Linux)</div></div>
    `;
  }

  function renderResultsGrid(items) {
    const grid = $("resultsGrid");
    const empty = $("resultsEmpty");
    if (!items.length) {
      grid.innerHTML = "";
      empty.style.display = "block";
      return;
    }
    empty.style.display = "none";
    grid.innerHTML = items
      .map((it) => {
        const checked = S.selectedIds.has(it.id) ? "checked" : "";
        const selCls = S.selectedIds.has(it.id) ? "selected" : "";
        const stCls = it.status === "ok" ? "ok" : it.status === "error" ? "err" : "";
        const tiersHtml = (it.tiers || []).map((t) => `<span class="chip tier">${tierLabel(t)}</span>`).join("");
        const localHit = it.local && it.local.find((l) => l.exists_on_disk);
        const linkCnt = (it.links && it.links.length) || (it.url ? 1 : 0);
        const pct = it.cycle_pct != null ? Math.min(140, it.cycle_pct) : null;
        const barCls = pct > 110 ? "due" : pct > 80 ? "warn" : "";
        return `
        <article class="entry-card ${selCls}" data-cat="${esc(it.category)}" data-id="${esc(it.id)}">
          <div class="entry-head">
            <div class="entry-title-wrap">
              <input type="checkbox" class="entry-chk" data-id="${esc(it.id)}" ${checked} aria-label="Select ${esc(it.name)}" style="margin-top:3px;cursor:pointer;">
              <div>
                <div class="entry-title" data-open="${esc(it.id)}">${esc(it.name)}</div>
                <div class="entry-id">${esc(it.id)} · ${esc(it.category_title || it.category)}</div>
              </div>
            </div>
            <span class="size-pill">${esc(it.size_human || humanBytes(it.effective_bytes))}</span>
          </div>
          ${it.notes ? `<p class="entry-notes">${esc(it.notes)}</p>` : ""}
          <div class="chip-row">
            <span class="chip ${stCls}">${esc(it.latest_snapshot || it.snapshot_seen || "manual")}</span>
            <span class="chip" title="Average days between new snapshots">⏱ ${esc(it.avg_label || it.cadence_bucket || "?")}</span>
            <span class="chip">${esc(it.format_norm || it.format || "?")}</span>
            ${localHit ? `<span class="chip ok">✓ On drive</span>` : ""}
            ${it.category === "ai" && it.is_downloadable ? `<span class="chip ai">Direct GGUF</span>` : ""}
            ${tiersHtml}
          </div>
          ${pct != null ? `<div class="cycle-bar" title="Cycle progress: ${it.age_days ?? "?"}d old vs ${it.avg_update_days}d avg (${it.cycle_pct}%)"><div class="cycle-fill ${barCls}" style="width:${Math.min(100, pct)}%"></div></div>` : ""}
          <div class="entry-foot">
            <span>${esc(it.license_family || "")} · ${it.latest_date ? esc(it.latest_date) : "no date"}</span>
            <div style="display:flex;gap:6px;">
              <button class="btn btn-sm btn-ghost" data-open="${esc(it.id)}">Details &amp; ${linkCnt} link${linkCnt === 1 ? "" : "s"} →</button>
            </div>
          </div>
        </article>`;
      })
      .join("");
  }

  function updateSelectionUI() {
    const n = S.selectedIds.size;
    $("selCount").textContent = String(n);
    $("btnClearSelection").style.display = n > 0 ? "inline-flex" : "none";
    $("btnSendToWizard").style.display = n > 0 ? "inline-flex" : "none";
  }

  function activeExportItems() {
    if (S.selectedIds.size > 0) {
      return S.allItems.filter((i) => S.selectedIds.has(i.id));
    }
    return S.filteredItems;
  }

  // -------------------- Detail Drawer --------------------

  async function openDetail(id) {
    let it = S.allItems.find((x) => x.id === id);
    if (S.appMode) {
      try {
        it = await apiGet(`/api/entry/${encodeURIComponent(id)}`);
      } catch (_) {}
    }
    if (!it) return;
    $("drawerTitle").textContent = it.name;
    $("drawerId").textContent = `${it.id} · ${it.publisher || "Unknown publisher"}`;

    const linksHtml = (it.links || [])
      .map(
        (lk) => `
      <div class="link-item">
        <div style="min-width:0;">
          <div style="font-size:11px;font-weight:700;color:var(--text-dim);">${esc(lk.label || lk.link_type)} <span class="chip">${esc(lk.link_type)}</span></div>
          <a class="url" href="${esc(lk.url)}" target="_blank" rel="noopener">${esc(lk.url)}</a>
        </div>
        <button class="btn btn-sm" data-copy-url="${esc(lk.url)}">Copy</button>
      </div>`
      )
      .join("");

    const histHtml =
      it.history && it.history.length
        ? `<div class="chip-row">${it.history
            .map((h) => `<span class="chip">${esc(h.version)}${h.observed_date ? " (" + esc(h.observed_date) + ")" : ""}</span>`)
            .join("")}</div>`
        : `<span style="color:var(--text-muted);font-size:12px;">Single snapshot recorded so far. History accumulates automatically with CI runs.</span>`;

    const relsHtml =
      it.relations && it.relations.length
        ? `<div style="display:flex;flex-direction:column;gap:6px;">${it.relations
            .map(
              (r) => `
          <div class="link-item" style="cursor:pointer;" data-open="${esc(r.target_id)}">
            <div>
              <strong>${esc(r.target_name || r.target_id)}</strong>
              <div style="font-size:11px;color:var(--text-dim);">${esc(r.relation_type)} — ${esc(r.reason || "")}</div>
            </div>
            <span class="chip">Open →</span>
          </div>`
            )
            .join("")}</div>`
        : `<span style="color:var(--text-muted);font-size:12px;">No linked variants or tools recorded.</span>`;

    $("drawerBody").innerHTML = `
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn btn-sm btn-primary" id="drExportPdf">Export Card PDF</button>
        <button class="btn btn-sm" id="drExportPng">Export PNG</button>
        <button class="btn btn-sm" id="drCopyLinks">Copy All Links (${(it.links || []).length})</button>
        <button class="btn btn-sm" id="drAddWiz">+ Add to Drive Wizard</button>
      </div>
      <div class="card" style="background:var(--bg-card);display:grid;grid-template-columns:1fr 1fr;gap:10px;font-size:12.5px;">
        <div><span style="color:var(--text-muted);display:block;font-size:11px;">CATEGORY</span>${esc(it.category_title || it.category)}</div>
        <div><span style="color:var(--text-muted);display:block;font-size:11px;">SIZE</span><strong>${esc(it.size_human)}</strong> ${it.size_bytes ? `(${Number(it.size_bytes).toLocaleString()} B)` : ""}</div>
        <div><span style="color:var(--text-muted);display:block;font-size:11px;">LATEST SNAPSHOT</span>${esc(it.latest_snapshot || it.snapshot_seen || "?")} (${esc(it.latest_date || "n/a")})</div>
        <div><span style="color:var(--text-muted);display:block;font-size:11px;">AVG UPDATE TIME</span><strong>${esc(it.avg_label || "?")}</strong> (${esc(it.update_interval_source || "n/a")})</div>
        <div><span style="color:var(--text-muted);display:block;font-size:11px;">NEXT EXPECTED</span>${esc(it.next_expected_date || "—")} ${it.age_days != null ? `(age ${it.age_days} d)` : ""}</div>
        <div><span style="color:var(--text-muted);display:block;font-size:11px;">FORMAT / CHECK</span>${esc(it.format || "?")} · <code>${esc(it.check_type || "none")}</code></div>
        <div><span style="color:var(--text-muted);display:block;font-size:11px;">LICENSE</span>${esc(it.license || "?")}</div>
        <div><span style="color:var(--text-muted);display:block;font-size:11px;">STORAGE KITS</span>${(it.tiers || []).map(tierLabel).join(", ") || "Optional / custom"}</div>
      </div>
      ${it.notes ? `<div><h4 style="margin:0 0 4px;">Details &amp; Notes</h4><p style="margin:0;font-size:13px;color:var(--text-dim);">${esc(it.notes)} ${esc(it.size_note || "")}</p></div>` : ""}
      <div><h4 style="margin:0 0 4px;">Publisher Cadence &amp; Refresh Advice</h4><p style="margin:0;font-size:12.5px;color:var(--text-dim);">${esc(it.cadence || "—")}<br><em>Refresh:</em> ${esc(it.refresh || "—")}</p></div>
      <div><h4 style="margin:0 0 6px;">Extracted Links (${(it.links || []).length})</h4><div style="display:flex;flex-direction:column;gap:6px;">${linksHtml || "No links"}</div></div>
      <div><h4 style="margin:0 0 6px;">Observed Snapshot History</h4>${histHtml}</div>
      <div><h4 style="margin:0 0 6px;">Related Items &amp; Required Tools</h4>${relsHtml}</div>
      ${it.checksum_desc ? `<div style="font-size:11.8px;color:var(--text-muted);"><strong>Checksum:</strong> ${esc(it.checksum_desc)}</div>` : ""}
    `;

    $("drExportPdf").onclick = () => triggerExport("pdf", [it], it.name);
    $("drExportPng").onclick = () => triggerExport("png", [it], it.name);
    $("drCopyLinks").onclick = () => copyText((it.links || []).map((l) => l.url).join("\n"), "Copied all URLs for " + it.id);
    $("drAddWiz").onclick = () => {
      S.wizIds.add(it.id);
      toast(`Added ${it.id} to Drive Setup Wizard selection`, "ok");
    };

    $("backdrop").classList.add("show");
    $("detailDrawer").classList.add("show");
    $("detailDrawer").setAttribute("aria-hidden", "false");
  }

  function closeOverlays() {
    $("backdrop").classList.remove("show");
    $("detailDrawer").classList.remove("show");
    $("detailDrawer").setAttribute("aria-hidden", "true");
    document.querySelectorAll(".modal").forEach((m) => m.classList.remove("show"));
  }

  function openModal(id) {
    $("backdrop").classList.add("show");
    $(id).classList.add("show");
  }

  async function copyText(txt, okMsg = "Copied to clipboard") {
    try {
      await navigator.clipboard.writeText(txt);
      toast(okMsg, "ok");
    } catch (_) {
      const ta = document.createElement("textarea");
      ta.value = txt;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      toast(okMsg, "ok");
    }
  }

  // -------------------- Categories View --------------------

  function renderCategories() {
    const cats = S.boot.categories || {};
    const mCats = S.boot.metrics_categories || {};
    const groups = new Map();
    S.allItems.forEach((it) => {
      if (!groups.has(it.category)) groups.set(it.category, []);
      groups.get(it.category).push(it);
    });
    const keys = [...Object.keys(cats).filter((k) => groups.has(k)), ...[...groups.keys()].filter((k) => !cats[k])];
    $("catGrid").innerHTML = keys
      .map((k) => {
        const list = groups.get(k);
        const bytes = list.reduce((a, x) => a + (x.effective_bytes || 0), 0);
        const cm = mCats[k] || {};
        const avgObs = cm.observed_avg_days != null ? `${cm.observed_avg_days} d` : cm.combined_avg_days != null ? `~${cm.combined_avg_days} d` : "—";
        const dlCnt = list.filter((x) => x.is_downloadable).length;
        return `
        <div class="cat-card" data-jump-cat="${esc(k)}">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="chip">${esc(k)}</span>
            <span class="size-pill">${list.length} items</span>
          </div>
          <h3 style="margin-top:8px;">${esc(cats[k] || k)}</h3>
          <div class="cat-meta">
            <div><strong>${esc(humanBytes(bytes))}</strong>Total catalog size</div>
            <div><strong>${esc(avgObs)}</strong>Avg update interval</div>
            <div><strong>${dlCnt} / ${list.length}</strong>Auto-downloadable</div>
            <div><strong>${cm.avg_age_days != null ? cm.avg_age_days + " d" : "—"}</strong>Avg snapshot age</div>
          </div>
        </div>`;
      })
      .join("");
  }

  // -------------------- Update Cadence & Freshness View --------------------

  function renderCadenceView() {
    const ms = S.boot.metrics_summary || {};
    const mCats = S.boot.metrics_categories || {};
    $("cadenceCheckedAt").textContent = S.boot.checked_at ? `Last CI check: ${S.boot.checked_at.replace("T", " ").slice(0, 19)} UTC` : "Catalog snapshot data";

    $("cadenceKpis").innerHTML = `
      <div class="kpi"><div class="kpi-label">Live Verified Repos</div><div class="kpi-value">${ms.live_ok ?? 0} / ${ms.total_entries ?? S.allItems.length}</div><div class="kpi-sub">${ms.live_manual ?? 0} manual · ${ms.live_error ?? 0} errors</div></div>
      <div class="kpi"><div class="kpi-label">Mean Update Time</div><div class="kpi-value">${ms.observed_avg_days != null ? ms.observed_avg_days + " d" : "—"}</div><div class="kpi-sub">Across ${ms.observed_count ?? 0} repos with multi-snapshot history</div></div>
      <div class="kpi"><div class="kpi-label">Median Update Time</div><div class="kpi-value">${ms.observed_median_days != null ? ms.observed_median_days + " d" : "—"}</div><div class="kpi-sub">Typical interval between releases</div></div>
      <div class="kpi"><div class="kpi-label">Mean Current Age</div><div class="kpi-value">${ms.avg_age_days != null ? ms.avg_age_days + " d" : "—"}</div><div class="kpi-sub">Days since newest upstream snapshot</div></div>
    `;

    // Category velocity horizontal bar chart
    const catRows = Object.entries(mCats)
      .filter(([, v]) => v.observed_avg_days != null)
      .sort((a, b) => a[1].observed_avg_days - b[1].observed_avg_days);
    const maxDays = Math.max(1, ...catRows.map(([, v]) => v.observed_avg_days));
    $("catVelocityChart").innerHTML = catRows.length
      ? catRows
          .map(
            ([k, v]) => `
        <div class="chart-bar-row">
          <span title="${esc(v.observed_count)} of ${v.total} observed" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(v.title || k)} <small style="color:var(--text-muted);">(${v.observed_count})</small></span>
          <div class="chart-track"><div class="chart-fill" style="width:${Math.max(3, (v.observed_avg_days / maxDays) * 100)}%;"></div></div>
          <strong style="text-align:right;font-size:12px;">${v.observed_avg_days} d</strong>
        </div>`
          )
          .join("")
      : `<p style="color:var(--text-muted);">No multi-snapshot history loaded yet.</p>`;

    // Cadence distribution pills
    const dist = ms.cadence_distribution || {};
    const distSorted = Object.entries(dist).sort((a, b) => b[1] - a[1]);
    $("cadenceDistChart").innerHTML = `<div class="chip-row">${distSorted
      .map(([k, c]) => `<span class="chip"><strong>${esc(k)}</strong>: ${c}</span>`)
      .join("")}</div>`;

    // Due soon list
    const due = (ms.due_soon || []).slice(0, 7);
    $("dueSoonList").innerHTML = due.length
      ? due
          .map(
            (d) => `
        <div style="display:flex;justify-content:space-between;align-items:center;padding:5px 0;border-bottom:1px solid var(--border);font-size:12px;cursor:pointer;" data-open="${esc(d.id)}">
          <code>${esc(d.id)}</code>
          <span style="color:var(--text-dim);">${d.age_days}d / ${d.avg_update_days}d avg · <strong style="color:${d.cycle_pct >= 100 ? "var(--warn)" : "var(--accent)"};">${d.cycle_pct}%</strong></span>
        </div>`
          )
          .join("")
      : `<span style="color:var(--text-muted);font-size:12px;">No cycle estimates available.</span>`;

    renderCadenceTable();
  }

  function renderCadenceTable() {
    const q = ($("cadFilterInput").value || "").toLowerCase().trim();
    const src = $("cadSourceFilter").value;
    const rows = S.allItems
      .filter((it) => {
        if (src && it.update_interval_source !== src) return false;
        if (q && !`${it.id} ${it.name} ${it.category}`.toLowerCase().includes(q)) return false;
        return true;
      })
      .sort((a, b) => (a.avg_update_days ?? 1e9) - (b.avg_update_days ?? 1e9));

    $("cadenceTableBody").innerHTML = rows
      .map((it) => {
        const stCls = it.status === "ok" ? "ok" : it.status === "error" ? "err" : "";
        const pct = it.cycle_pct != null ? `${Math.round(it.cycle_pct)}%` : "—";
        return `
        <tr style="cursor:pointer;" data-open="${esc(it.id)}">
          <td><strong>${esc(it.name)}</strong><br><code style="font-size:10.5px;color:var(--text-muted);">${esc(it.id)}</code></td>
          <td>${esc(it.category)}</td>
          <td><code>${esc((it.latest_snapshot || it.snapshot_seen || "—").slice(0, 26))}</code></td>
          <td>${esc(it.latest_date || "—")}</td>
          <td>${it.age_days != null ? it.age_days : "—"}</td>
          <td><strong>${esc(it.avg_label || "—")}</strong></td>
          <td>${it.observed_snapshots || 0}</td>
          <td>${esc(it.next_expected_date || "—")}</td>
          <td>${pct}</td>
          <td><span class="chip ${stCls}">${esc(it.flag || it.status || "ok")}</span></td>
        </tr>`;
      })
      .join("");
  }

  // -------------------- Export Engine (Server + Client-Side Fallback PDF & PNG) --------------------

  function triggerExport(fmt, overrideItems = null, overrideTitle = null) {
    const items = overrideItems || activeExportItems();
    if (!items.length) {
      toast("No items to export.", "warn");
      return;
    }
    const q = $("qInput").value.trim();
    const title = overrideTitle || "Offline Knowledge Vault — Results Dossier";
    const stamp = new Date().toISOString().slice(0, 16).replace(/[-:T]/g, "");

    // In browser, PNG via high-DPI HTML5 Canvas produces ultra-crisp anti-aliased typography!
    if (fmt === "png") {
      renderCanvasPng(items, title, q, `okv-results-${stamp}.png`);
      toast(`Downloaded crisp PNG image (${items.length} items)`, "ok");
      return;
    }

    if (S.appMode) {
      const qs = new URLSearchParams({ format: fmt, title, q });
      if (overrideItems || S.selectedIds.size > 0) {
        qs.set("ids", items.map((i) => i.id).join(","));
      } else {
        const p = currentFilterParams();
        Object.entries(p).forEach(([k, v]) => { if (v && k !== "format") qs.set(k, v); });
        if (p.format) qs.set("format_filter", p.format);
      }
      window.location.href = `/api/export?${qs.toString()}`;
      toast(`Downloading ${fmt.toUpperCase()} (${items.length} items)…`, "ok");
      return;
    }

    // Pure client-side exports in Browser Fallback Mode (zero server needed!)
    if (fmt === "pdf") {
      const pdfBytes = buildClientPdf(items, title, q);
      downloadBlob(new Blob([pdfBytes], { type: "application/pdf" }), `okv-results-${stamp}.pdf`);
      toast(`Downloaded clickable PDF (${items.length} items)`, "ok");
    } else if (fmt === "svg") {
      const svg = buildClientSvg(items, title, q);
      downloadBlob(new Blob([svg], { type: "image/svg+xml;charset=utf-8" }), `okv-results-${stamp}.svg`);
      toast(`Downloaded SVG image (${items.length} items)`, "ok");
    } else if (fmt === "csv") {
      const cols = ["id", "name", "category", "format", "latest_snapshot", "latest_date", "avg_label", "size_human", "license", "url", "notes"];
      const qcsv = (v) => `"${String(v == null ? "" : v).replace(/"/g, '""')}"`;
      const lines = [cols.join(","), ...items.map((it) => cols.map((c) => qcsv(it[c])).join(","))];
      downloadBlob(new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8" }), `okv-results-${stamp}.csv`);
    } else if (fmt === "json") {
      downloadBlob(new Blob([JSON.stringify({ title, query: q, count: items.length, items }, null, 2)], { type: "application/json" }), `okv-results-${stamp}.json`);
    } else if (fmt === "aria2") {
      const lines = ["# aria2c download list (run: aria2c -c -s 4 -i file.txt)", ""];
      items.forEach((it) => {
        if (!it.is_downloadable) return;
        const m4 = (it.links || []).find((l) => l.link_type === "metalink");
        const u = (m4 && m4.url) || it.latest_url || it.url;
        if (u && u.startsWith("http")) lines.push(u, `  dir=${it.category}`, "");
      });
      downloadBlob(new Blob([lines.join("\n")], { type: "text/plain;charset=utf-8" }), `okv-aria2-${stamp}.txt`);
    }
  }

  function renderCanvasPng(items, title, query, filename) {
    const shown = items.slice(0, 60);
    const trunc = items.length - shown.length;
    const scale = 2;
    const W = 1200;
    const pad = 34;
    const wrap = (txt, maxChars) => {
      const words = String(txt || "").split(/\s+/).filter(Boolean);
      const out = [];
      let line = "";
      for (const w of words) {
        if ((line + " " + w).trim().length > maxChars) {
          if (line) out.push(line);
          line = w;
        } else {
          line = (line + " " + w).trim();
        }
      }
      if (line) out.push(line);
      return out;
    };
    const layouts = shown.map((it, idx) => {
      const notes = wrap(it.notes || "", 125).slice(0, 2);
      const links = (it.links || (it.url ? [{ link_type: "url", url: it.url }] : [])).slice(0, 4);
      const ch = 68 + notes.length * 18 + links.length * 17;
      return { it, idx: idx + 1, notes, links, ch };
    });
    const H = Math.min(16000, 194 + layouts.reduce((a, x) => a + x.ch + 12, 0) + (trunc > 0 ? 44 : 0) + 42);
    const canvas = document.createElement("canvas");
    canvas.width = W * scale;
    canvas.height = H * scale;
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);

    ctx.fillStyle = "#0b1120";
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(0, 0, W, 114);
    ctx.fillStyle = "#38bdf8";
    ctx.fillRect(0, 114, W, 4);

    ctx.fillStyle = "#f8fafc";
    ctx.font = "800 24px -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif";
    ctx.fillText(title.slice(0, 66), pad, 44);
    ctx.fillStyle = "#94a3b8";
    ctx.font = "13px -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif";
    ctx.fillText(`Generated ${new Date().toISOString().slice(0, 16).replace("T", " ")} UTC  •  Query: ${query || "All sources"}`, pad, 70);
    ctx.fillStyle = "#38bdf8";
    ctx.font = "12px monospace";
    ctx.fillText("https://github.com/maximusmaximus/offline-knowledge-vault", pad, 95);

    const totB = items.reduce((a, i) => a + (i.effective_bytes || 0), 0);
    const totL = items.reduce((a, i) => a + ((i.links && i.links.length) || 1), 0);
    ctx.fillStyle = "#162238";
    ctx.strokeStyle = "#243554";
    ctx.fillRect(pad, 130, W - 2 * pad, 40);
    ctx.strokeRect(pad, 130, W - 2 * pad, 40);
    ctx.fillStyle = "#e2e8f0";
    ctx.font = "600 13px -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif";
    ctx.fillText(`Items: ${items.length}     |     Total Size: ${humanBytes(totB)}     |     Extracted Links: ${totL}     |     Categories: ${new Set(items.map((i) => i.category)).size}`, pad + 18, 155);

    let y = 184;
    for (const row of layouts) {
      if (y + row.ch > H - 36) break;
      ctx.fillStyle = "#15213a";
      ctx.fillRect(pad, y, W - 2 * pad, row.ch);
      ctx.strokeStyle = "#243554";
      ctx.strokeRect(pad, y, W - 2 * pad, row.ch);
      ctx.fillStyle = "#38bdf8";
      ctx.fillRect(pad, y, 5, row.ch);

      ctx.fillStyle = "#f1f5f9";
      ctx.font = "700 15px -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif";
      ctx.fillText(`${row.idx}. ${row.it.name}`.slice(0, 92), pad + 18, y + 25);

      const szText = row.it.size_human || humanBytes(row.it.effective_bytes);
      ctx.fillStyle = "#1e3a5f";
      ctx.fillRect(W - pad - 110, y + 9, 96, 23);
      ctx.fillStyle = "#7dd3fc";
      ctx.font = "700 11.5px -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(szText, W - pad - 62, y + 24);
      ctx.textAlign = "left";

      ctx.fillStyle = "#94a3b8";
      ctx.font = "11.5px -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif";
      ctx.fillText(
        `${row.it.id}  •  ${row.it.category_title || row.it.category}  •  ${row.it.format || "?"}  •  Snapshot: ${row.it.latest_snapshot || "?"}  •  Avg update: ${row.it.avg_label || "?"}  •  ${row.it.license || "?"}`.slice(0, 134),
        pad + 18,
        y + 45
      );
      let ny = y + 64;
      ctx.fillStyle = "#cbd5e1";
      ctx.font = "12px -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif";
      row.notes.forEach((nl) => { ctx.fillText(nl, pad + 18, ny); ny += 18; });
      ctx.fillStyle = "#38bdf8";
      ctx.font = "11px monospace";
      row.links.forEach((lk) => {
        const line = `[${String(lk.link_type || "url").toUpperCase()}] ${lk.url}`;
        ctx.fillText(line.length > 122 ? line.slice(0, 119) + "..." : line, pad + 18, ny);
        ny += 17;
      });
      y += row.ch + 12;
    }
    if (trunc > 0) {
      ctx.fillStyle = "#94a3b8";
      ctx.font = "13px -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif";
      ctx.fillText(`… plus ${trunc} additional item(s). Export PDF, CSV, or JSON for the full list.`, pad, y + 20);
    }
    ctx.fillStyle = "#64748b";
    ctx.font = "11px -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif";
    ctx.fillText("Offline Knowledge Vault — High-DPI PNG Results Snapshot", pad, H - 14);
    canvas.toBlob((blob) => { if (blob) downloadBlob(blob, filename); }, "image/png");
  }

  function buildClientSvg(items, title, query) {
    const shown = items.slice(0, 80);
    const W = 1200, pad = 32;
    let y = 160;
    const cards = shown.map((it, idx) => {
      const links = (it.links || (it.url ? [{ link_type: "url", url: it.url }] : [])).slice(0, 3);
      const ch = 64 + links.length * 16;
      const out = `<rect x="${pad}" y="${y}" width="${W - 2 * pad}" height="${ch}" rx="8" fill="#15213a" stroke="#243554"/>
        <rect x="${pad}" y="${y}" width="4" height="${ch}" fill="#38bdf8"/>
        <text x="${pad + 16}" y="${y + 24}" fill="#f1f5f9" font-size="14.5" font-weight="700">${esc(`${idx + 1}. ${it.name}`.slice(0, 94))}</text>
        <text x="${W - pad - 14}" y="${y + 24}" text-anchor="end" fill="#7dd3fc" font-size="12" font-weight="700">${esc(it.size_human)}</text>
        <text x="${pad + 16}" y="${y + 44}" fill="#94a3b8" font-size="11">${esc(`${it.id} • ${it.category} • ${it.latest_snapshot} • Avg: ${it.avg_label}`.slice(0, 128))}</text>` +
        links.map((lk, li) => `<a href="${esc(lk.url)}" target="_blank"><text x="${pad + 16}" y="${y + 62 + li * 16}" fill="#38bdf8" font-family="monospace" font-size="10.5">[${esc(lk.link_type)}] ${esc(lk.url.slice(0, 114))}</text></a>`).join("");
      y += ch + 10;
      return out;
    });
    return `<?xml version="1.0" encoding="UTF-8"?><svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${y + 40}" font-family="-apple-system,Segoe UI,Roboto,sans-serif">
      <rect width="100%" height="100%" fill="#0b1120"/>
      <rect width="100%" height="104" fill="#0f172a"/><rect y="104" width="100%" height="4" fill="#38bdf8"/>
      <text x="${pad}" y="44" fill="#f8fafc" font-size="22" font-weight="800">${esc(title)}</text>
      <text x="${pad}" y="70" fill="#94a3b8" font-size="12.5">Query: ${esc(query || "All")} • Items: ${items.length}</text>
      ${cards.join("\n")}</svg>`;
  }

  function buildClientPdf(items, title, query) {
    // Pure-JS valid PDF 1.4 generator with clickable /URI annotations (used in offline fallback mode)
    const clean = (s) =>
      String(s == null ? "" : s)
        .replace(/[^\x20-\x7e]/g, " ")
        .replace(/\\/g, "\\\\")
        .replace(/\(/g, "\\(")
        .replace(/\)/g, "\\)");
    const pw = 612, ph = 792, mx = 36, cw = pw - 2 * mx;
    const pages = [];
    let ops = [], annots = [], y = ph;
    const startPage = (first) => {
      if (ops.length) pages.push({ ops, annots });
      ops = []; annots = [];
      if (first) {
        ops.push(`0.07 0.11 0.18 rg 0 ${ph - 88} ${pw} 88 re f 0.15 0.56 0.89 rg 0 ${ph - 92} ${pw} 4 re f`);
        ops.push(`1 1 1 rg BT /F2 15 Tf ${mx} ${ph - 38} Td (${clean(title.slice(0, 68))}) Tj ET`);
        ops.push(`0.8 0.87 0.95 rg BT /F1 8.5 Tf ${mx} ${ph - 58} Td (Items: ${items.length}  |  Total: ${clean(humanBytes(items.reduce((a, i) => a + (i.effective_bytes || 0), 0)))}  |  Query: ${clean(query || "All")}) Tj ET`);
        y = ph - 110;
      } else {
        ops.push(`0.07 0.11 0.18 rg 0 ${ph - 28} ${pw} 28 re f 1 1 1 rg BT /F2 8.5 Tf ${mx} ${ph - 18} Td (${clean(title.slice(0, 72))} (cont.)) Tj ET`);
        y = ph - 44;
      }
    };
    startPage(true);
    items.forEach((it, idx) => {
      const links = (it.links || (it.url ? [{ link_type: "url", url: it.url }] : [])).slice(0, 5);
      const ch = 40 + links.length * 10;
      if (y - ch < 44) startPage(false);
      const by = y - ch;
      ops.push(`0.97 0.98 1 rg ${mx} ${by} ${cw} ${ch} re f 0.82 0.86 0.92 RG 0.5 w ${mx} ${by} ${cw} ${ch} re S 0.15 0.56 0.89 rg ${mx} ${by} 3 ${ch} re f`);
      ops.push(`0.07 0.11 0.18 rg BT /F2 9.2 Tf ${mx + 10} ${y - 13} Td (${clean(`${idx + 1}. ${it.name}`.slice(0, 86))}) Tj ET`);
      ops.push(`0.28 0.36 0.46 rg BT /F1 7.4 Tf ${mx + 10} ${y - 25} Td (${clean(`ID: ${it.id} | ${it.category} | ${it.size_human} | Snap: ${it.latest_snapshot} | Avg: ${it.avg_label}`.slice(0, 110))}) Tj ET`);
      let ly = y - 36;
      links.forEach((lk) => {
        const disp = `[${String(lk.link_type || "url").toUpperCase().slice(0, 10)}] ${lk.url}`;
        ops.push(`0.08 0.37 0.72 rg BT /F3 6.7 Tf ${mx + 10} ${ly} Td (${clean(disp.slice(0, 108))}) Tj ET`);
        if (lk.url && lk.url.startsWith("http")) annots.push([mx + 10, ly - 2, mx + 10 + Math.min(cw - 20, disp.length * 4), ly + 7, lk.url]);
        ly -= 10;
      });
      y = by - 6;
    });
    pages.push({ ops, annots });

    const objs = [
      "<< /Type /Catalog /Pages 2 0 R >>",
      "",
      "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
      "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
      "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ];
    const addObj = (s) => { objs.push(s); return objs.length; };
    const pids = pages.map((pg, i) => {
      pg.ops.push(`0.42 0.48 0.56 rg BT /F1 7.5 Tf ${mx} 20 Td (Offline Knowledge Vault -- Page ${i + 1} of ${pages.length}) Tj ET`);
      const st = pg.ops.join("\n");
      const sid = addObj(`<< /Length ${st.length} >>\nstream\n${st}\nendstream`);
      const aids = pg.annots.map(([x1, y1, x2, y2, u]) => addObj(`<< /Type /Annot /Subtype /Link /Rect [${x1} ${y1} ${x2} ${y2}] /Border [0 0 0] /A << /Type /Action /S /URI /URI (${clean(u)}) >> >>`));
      return addObj(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${pw} ${ph}] /Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> /Contents ${sid} 0 R${aids.length ? ` /Annots [${aids.map((a) => a + " 0 R").join(" ")}]` : ""} >>`);
    });
    objs[1] = `<< /Type /Pages /Kids [${pids.map((p) => p + " 0 R").join(" ")}] /Count ${pids.length} >>`;
    let out = "%PDF-1.4\n";
    const offs = [0];
    objs.forEach((o, i) => { offs.push(out.length); out += `${i + 1} 0 obj\n${o}\nendobj\n`; });
    const xref = out.length;
    out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n` + offs.slice(1).map((o) => String(o).padStart(10, "0") + " 00000 n \n").join("");
    out += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`;
    return new TextEncoder().encode(out);
  }

  // -------------------- Links Modal --------------------

  function openLinksModal() {
    S.linksItems = activeExportItems();
    renderLinksModalText();
    openModal("linksModal");
  }

  function renderLinksModalText() {
    const ftype = $("linksTypeFilter").value;
    const urls = [];
    S.linksItems.forEach((it) => {
      (it.links || []).forEach((lk) => {
        if (!ftype || lk.link_type === ftype) urls.push(lk.url);
      });
    });
    const unique = [...new Set(urls)];
    $("linksModalTitle").textContent = `Extracted Links — ${unique.length} unique URLs from ${S.linksItems.length} items`;
    $("linksTextarea").value = unique.join("\n");
  }

  // -------------------- First-Run Drive Setup Wizard --------------------

  async function initWizard() {
    if (S.wizIds.size === 0 && S.boot && S.boot.kits && S.boot.kits.length) {
      applyWizardKit(2);
    }
    await loadWizardDrives();
    renderWizardKits();
    setWizardStep(S.wizStep);
  }

  async function loadWizardDrives() {
    const grid = $("wizDriveGrid");
    if (!S.appMode) {
      grid.innerHTML = [
        { name: "2 GB USB Stick", gb: 2, fs: "EXFAT" },
        { name: "64 GB USB / microSD", gb: 64, fs: "EXFAT" },
        { name: "256 GB Portable SSD", gb: 256, fs: "EXFAT" },
        { name: "1 TB External SSD", gb: 1000, fs: "EXFAT" },
        { name: "4 TB Archive Drive", gb: 4000, fs: "NTFS" },
        { name: "8 TB Expedition Vault", gb: 8000, fs: "EXFAT" },
      ]
        .map(
          (d) => `
        <div class="drive-card" data-sim-gb="${d.gb}">
          <strong>${esc(d.name)}</strong>
          <div style="font-size:12px;color:var(--text-dim);margin-top:4px;">${d.gb} GB decimal free · ${d.fs} (simulated)</div>
        </div>`
        )
        .join("");
      if (!$("wizDestInput").value) $("wizDestInput").value = "E:\\OfflineKnowledgeVault";
      return;
    }

    try {
      const res = await apiGet("/api/drives");
      S.wizDrives = res.drives || [];
      if (!S.wizSelectedDrive && S.wizDrives.length) {
        S.wizSelectedDrive = S.wizDrives[0];
        $("wizDestInput").value = S.wizSelectedDrive.suggested_vault_path;
      }
      grid.innerHTML = S.wizDrives
        .map((d, idx) => {
          const sel = S.wizSelectedDrive && S.wizSelectedDrive.path === d.path ? "selected" : "";
          const badge = d.removable
            ? `<span class="chip ok">Removable USB/SD</span>`
            : d.is_system
            ? `<span class="chip">System drive</span>`
            : `<span class="chip tier">Secondary drive</span>`;
          return `
          <div class="drive-card ${sel}" data-drive-idx="${idx}">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <strong>${esc(d.name)}</strong>
              ${badge}
            </div>
            <div class="cap-bar"><div class="cap-seg data" style="width:${d.used_pct}%;"></div></div>
            <div style="display:flex;justify-content:space-between;font-size:12px;color:var(--text-dim);">
              <span><strong style="color:var(--text);">${esc(d.free_human)}</strong> free</span>
              <span>${esc(d.total_human)} total · ${esc(d.filesystem)}</span>
            </div>
            ${d.fat32_warning ? `<div class="chip warn" style="margin-top:6px;">⚠ FAT32: max 4 GiB per file</div>` : ""}
            ${d.ntfs_readonly_warning ? `<div class="chip warn" style="margin-top:6px;">⚠ NTFS is read-only on macOS (use exFAT for RW)</div>` : ""}
            ${d.existing_vault ? `<div class="chip ok" style="margin-top:6px;">✓ Existing OKV Vault (${d.existing_vault.downloaded_count} items)</div>` : ""}
          </div>`;
        })
        .join("");
    } catch (ex) {
      grid.innerHTML = `<div class="notice-box warn">Could not enumerate drives: ${esc(ex.message)}</div>`;
    }
  }

  function applyWizardKit(tier) {
    S.wizKit = tier;
    const kit = (S.boot.kits || []).find((k) => k.tier === tier);
    S.wizIds = new Set(kit ? kit.ids : []);
    if ($("wizIncludeRuntimes").checked) {
      RUNTIME_IDS.forEach((id) => {
        if (S.allItems.some((x) => x.id === id)) S.wizIds.add(id);
      });
    }
    renderWizardKits();
    renderWizardItems();
    recalcWizardFit();
  }

  function renderWizardKits() {
    const freeB = getWizardFreeBytes();
    $("wizKitGrid").innerHTML = (S.boot.kits || [])
      .map((k) => {
        const fits = k.total_bytes <= freeB;
        const act = S.wizKit === k.tier ? "active" : "";
        return `
        <button class="kit-card ${act} ${fits ? "" : "too-big"}" data-wiz-kit="${k.tier}">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong>${esc(k.label)} Kit</strong>
            <span class="chip ${fits ? "ok" : "err"}">${fits ? "FITS" : "TOO BIG"}</span>
          </div>
          <div style="font-size:12px;color:var(--text-dim);margin-top:4px;">${k.count} items · <strong>${esc(k.total_human)}</strong></div>
        </button>`;
      })
      .join("");
  }

  function getWizardFreeBytes() {
    if (S.appMode && S.wizSelectedDrive) return S.wizSelectedDrive.free_bytes;
    return Number($("wizSimGb").value || 64) * 1e9;
  }

  function effectiveWizIds() {
    const set = new Set(S.wizIds);
    if ($("wizIncludeRuntimes").checked) {
      RUNTIME_IDS.forEach((r) => {
        if (S.allItems.some((x) => x.id === r)) set.add(r);
      });
    }
    if ($("wizIncludeMacRuntimes") && $("wizIncludeMacRuntimes").checked) {
      MACOS_RUNTIME_IDS.forEach((r) => {
        if (S.allItems.some((x) => x.id === r)) set.add(r);
      });
    }
    return [...set];
  }

  function renderWizardItems() {
    const q = ($("wizItemFilter").value || "").toLowerCase().trim();
    const cat = $("wizCatFilter").value;
    const sort = $("wizItemSort").value;
    const incRt = $("wizIncludeRuntimes").checked;
    const incMacRt = !!($("wizIncludeMacRuntimes") && $("wizIncludeMacRuntimes").checked);

    const list = S.allItems.filter((it) => {
      if (cat && it.category !== cat) return false;
      if (q && !`${it.id} ${it.name} ${it.notes}`.toLowerCase().includes(q)) return false;
      return true;
    });
    list.sort((a, b) => {
      if (sort === "selected") {
        const sa = S.wizIds.has(a.id) ? 0 : 1;
        const sb = S.wizIds.has(b.id) ? 0 : 1;
        if (sa !== sb) return sa - sb;
        return (b.effective_bytes ?? 0) - (a.effective_bytes ?? 0);
      }
      if (sort === "size_asc") return (a.effective_bytes ?? 1e18) - (b.effective_bytes ?? 1e18);
      if (sort === "size_desc") return (b.effective_bytes ?? -1) - (a.effective_bytes ?? -1);
      return a.name.localeCompare(b.name);
    });

    $("wizItemsBody").innerHTML = list
      .map((it) => {
        const lockedWinLin = incRt && RUNTIME_IDS.includes(it.id);
        const lockedMac = incMacRt && MACOS_RUNTIME_IDS.includes(it.id);
        const locked = lockedWinLin || lockedMac;
        const chk = S.wizIds.has(it.id) || locked ? "checked" : "";
        return `
        <tr>
          <td><input type="checkbox" class="wiz-item-chk" data-id="${esc(it.id)}" ${chk} ${locked ? "disabled title='Required cross-platform runtime'" : ""}></td>
          <td>
            <strong>${esc(it.name)}</strong>
            ${lockedWinLin ? `<span class="chip tier">Win/Linux Runtime</span>` : ""}
            ${lockedMac ? `<span class="chip tier">macOS Runtime</span>` : ""}
            ${it.category === "ai" && it.is_downloadable ? `<span class="chip ai">Offline AI</span>` : ""}
            ${!it.is_downloadable ? `<span class="chip">Manual</span>` : ""}
            <br><code style="font-size:10.5px;color:var(--text-muted);">${esc(it.id)}</code>
          </td>
          <td>${esc(it.category)}</td>
          <td><code>${esc((it.latest_snapshot || "—").slice(0, 18))}</code></td>
          <td>${esc(it.avg_label || "—")}</td>
          <td style="text-align:right;font-weight:700;white-space:nowrap;">${esc(it.size_human)}</td>
        </tr>`;
      })
      .join("");
  }

  function computeLocalFit() {
    const ids = effectiveWizIds();
    const map = new Map(S.allItems.map((i) => [i.id, i]));
    const freeB = getWizardFreeBytes();
    const isFat32 = S.appMode && S.wizSelectedDrive ? !!S.wizSelectedDrive.fat32_warning : false;
    let total = 0, aiB = 0, rtB = 0;
    const tooLarge = [];
    ids.forEach((id) => {
      const it = map.get(id);
      if (!it || !it.effective_bytes) return;
      total += it.effective_bytes;
      if (it.category === "ai") aiB += it.effective_bytes;
      if (it.category === "software") rtB += it.effective_bytes;
      if (isFat32 && it.effective_bytes > FAT32_MAX) tooLarge.push(it);
    });
    const net = total + BUNDLE_OVERHEAD;
    const head = Math.round(net * 0.02);
    const req = net + head;
    const rem = freeB - req;
    const fitsSpace = req <= freeB;
    const fitsFat32 = tooLarge.length === 0;
    const reasons = [];
    if (ids.length === 0) reasons.push("Select at least one item.");
    if (!fitsSpace) reasons.push(`Exceeds free space by ${humanBytes(req - freeB)} (${humanBytes(req)} needed vs ${humanBytes(freeB)} free).`);
    if (!fitsFat32) reasons.push(`FAT32 cannot store files > 4 GiB: ${tooLarge.map((x) => x.id).slice(0, 3).join(", ")}. Reformat to exFAT or uncheck.`);
    const recAi = AI_MODELS.find((m) => m.bytes <= Math.max(0, rem) - 55e6);
    return {
      can_proceed: fitsSpace && fitsFat32 && ids.length > 0,
      fits_space: fitsSpace,
      fits_fat32: fitsFat32,
      reasons,
      item_count: ids.length,
      drive_free_bytes: freeB,
      drive_free_human: humanBytes(freeB),
      selected_total_bytes: total,
      selected_total_human: humanBytes(total),
      ai_bytes: aiB,
      runtime_bytes: rtB,
      headroom_bytes: head + BUNDLE_OVERHEAD,
      required_bytes: req,
      required_human: humanBytes(req),
      remaining_after_bytes: rem,
      remaining_after_human: humanBytes(Math.max(0, rem)),
      usage_pct: freeB > 0 ? Math.round((req / freeB) * 1000) / 10 : 100,
      fat32_too_large: tooLarge,
      filesystem: S.wizSelectedDrive ? S.wizSelectedDrive.filesystem : "EXFAT",
      recommended_ai: recAi || null,
    };
  }

  async function recalcWizardFit() {
    let fit = computeLocalFit();
    const dest = $("wizDestInput").value.trim();
    if (S.appMode && dest) {
      try {
        fit = await apiPost("/api/drives/fit", {
          dest,
          entry_ids: effectiveWizIds(),
          include_win_linux_runtimes: $("wizIncludeRuntimes").checked,
          include_macos_runtimes: !!($("wizIncludeMacRuntimes") && $("wizIncludeMacRuntimes").checked),
        });
      } catch (_) {}
    }
    S.wizFit = fit;

    // Mini banner on step 2
    const mini = $("wizMiniFit");
    mini.className = `fit-banner ${fit.can_proceed ? "ok" : "bad"}`;
    mini.innerHTML = fit.can_proceed
      ? `<div><strong>✓ FITS ON DRIVE</strong> — ${fit.item_count} items (${esc(fit.required_human)} incl. DB/fallback &amp; headroom) · <strong>${esc(fit.remaining_after_human)}</strong> remains free (${fit.usage_pct}% used).</div>`
      : `<div><strong>✕ WILL NOT FIT</strong> — ${esc(fit.reasons.join(" "))}</div>`;
    $("btnWizAutoTrim").style.display = !fit.fits_space ? "inline-flex" : "none";
    $("wizAiHint").textContent = fit.recommended_ai
      ? `Space left fits: ${fit.recommended_ai.label}`
      : fit.ai_bytes > 0
      ? `AI model selected (${humanBytes(fit.ai_bytes)})`
      : "Tight space for extra AI";

    // Detailed bar on step 3
    const freeB = Math.max(1, fit.drive_free_bytes);
    const dataB = Math.max(0, (fit.selected_total_bytes || 0) - (fit.ai_bytes || 0) - (fit.runtime_bytes || 0));
    const pData = Math.min(100, (dataB / freeB) * 100);
    const pAi = Math.min(100 - pData, ((fit.ai_bytes || 0) / freeB) * 100);
    const pRt = Math.min(100 - pData - pAi, ((fit.runtime_bytes || 0) / freeB) * 100);
    const pHead = Math.min(100 - pData - pAi - pRt, (((fit.headroom_bytes || 0) + (fit.bundle_overhead_bytes || 0)) / freeB) * 100);

    $("wizFitDetail").innerHTML = `
      <div class="fit-banner ${fit.can_proceed ? "ok" : "bad"}">
        <div>
          <strong style="font-size:15px;">${fit.can_proceed ? "✓ Verified: Selection fits cleanly on destination drive" : "✕ Blocked: Cannot proceed until selection fits"}</strong>
          <div style="font-size:12.5px;margin-top:3px;">${fit.can_proceed ? `Target: <code>${esc(dest)}</code> (${esc(fit.filesystem)}) — ${esc(fit.remaining_after_human)} stays free.` : esc(fit.reasons.join(" | "))}</div>
        </div>
        <span class="size-pill" style="font-size:13px;">${fit.usage_pct}% of free space</span>
      </div>
      <div class="cap-bar" style="height:18px;">
        ${fit.fits_space
          ? `<div class="cap-seg data" style="width:${pData}%;" title="Knowledge datasets"></div>
             <div class="cap-seg ai" style="width:${pAi}%;" title="Offline AI models"></div>
             <div class="cap-seg rt" style="width:${pRt}%;" title="Win/Linux runtimes"></div>
             <div class="cap-seg head" style="width:${pHead}%;" title="DB, fallback UI & headroom"></div>`
          : `<div class="cap-seg over" style="width:100%;"></div>`}
      </div>
      <div class="chip-row" style="font-size:11.5px;margin-bottom:6px;">
        <span class="chip"><span style="color:#38bdf8;">■</span> Knowledge Data: ${esc(humanBytes(dataB))}</span>
        <span class="chip"><span style="color:#a78bfa;">■</span> Offline AI: ${esc(humanBytes(fit.ai_bytes || 0))}</span>
        <span class="chip"><span style="color:#6366f1;">■</span> Win/Linux Software: ${esc(humanBytes(fit.runtime_bytes || 0))}</span>
        <span class="chip">DB + Headroom: ${esc(humanBytes((fit.headroom_bytes || 0) + (fit.bundle_overhead_bytes || 0)))}</span>
        <span class="chip ok">Free Available: ${esc(fit.drive_free_human)}</span>
      </div>
    `;

    // Strictly block Start Transfer unless it fits!
    $("btnWizNext2").disabled = !fit.can_proceed;
    $("btnWizStart").disabled = S.appMode ? !fit.can_proceed : effectiveWizIds().length === 0;

    if (!S.appMode) {
      const idsCsv = effectiveWizIds().join(",");
      $("wizCliPreview").textContent = `python scripts/okv.py download --id "${idsCsv}" --dest "${dest || "E:\\OfflineKnowledgeVault"}" --prune`;
    }
  }

  function autoTrimWizardToFit() {
    const freeB = getWizardFreeBytes();
    const map = new Map(S.allItems.map((i) => [i.id, i]));
    const removable = [...S.wizIds]
      .filter((id) => !RUNTIME_IDS.includes(id))
      .map((id) => map.get(id))
      .filter(Boolean)
      .sort((a, b) => (b.effective_bytes || 0) - (a.effective_bytes || 0));
    let removed = 0;
    while (computeLocalFit().required_bytes > freeB && removable.length) {
      const drop = removable.shift();
      S.wizIds.delete(drop.id);
      removed++;
    }
    S.wizKit = null;
    renderWizardKits();
    renderWizardItems();
    recalcWizardFit();
    toast(`Removed ${removed} largest item(s) to fit available drive space.`, "ok");
  }

  function setWizardStep(step) {
    S.wizStep = step;
    [1, 2, 3, 4].forEach((n) => {
      $(`wiz-step-${n}`).style.display = n === step ? "block" : "none";
      const pill = document.querySelector(`.step-pill[data-step="${n}"]`);
      if (pill) {
        pill.classList.toggle("active", n === step);
        pill.classList.toggle("done", n < step);
      }
    });
    if (step === 2) {
      $("wizDriveTargetTag").textContent = `${$("wizDestInput").value.trim() || "Target"} (${humanBytes(getWizardFreeBytes())} free)`;
      renderWizardKits();
      renderWizardItems();
      recalcWizardFit();
    } else if (step === 3) {
      recalcWizardFit();
    }
  }

  async function startWizardTransfer({ dryRun = false, stageOnly = false } = {}) {
    if (!S.appMode) {
      copyText($("wizCliPreview").textContent, "CLI download command copied!");
      return;
    }
    const dest = $("wizDestInput").value.trim();
    if (!dest) {
      toast("Enter a destination drive path first.", "warn");
      return;
    }
    if ($("wizOptNotify").checked && "Notification" in window && Notification.permission === "default") {
      try { await Notification.requestPermission(); } catch (_) {}
    }
    try {
      const maxGbVal = $("wizOptMaxGb") && $("wizOptMaxGb").value ? Number($("wizOptMaxGb").value) : null;
      const res = await apiPost("/api/transfers/start", {
        dest,
        entry_ids: effectiveWizIds(),
        kit: S.wizKit,
        include_win_linux_runtimes: $("wizIncludeRuntimes").checked,
        include_macos_runtimes: !!($("wizIncludeMacRuntimes") && $("wizIncludeMacRuntimes").checked),
        auto_update: $("wizOptAutoUpdate").checked,
        verify: $("wizOptVerify").checked,
        prune: $("wizOptPrune").checked,
        notify: $("wizOptNotify").checked,
        max_allocation_gb: maxGbVal && maxGbVal > 0 ? maxGbVal : null,
        dry_run: dryRun,
        stage_only: stageOnly,
      });
      S.wizJobId = res.job.id;
      S.activeJobId = res.job.id;
      S.activeJob = res.job;
      renderLiveTransferMonitor(res.job, true);
      ensureTransferPolling(true);
      setWizardStep(4);
      renderTransferProgress(res.job);
      if (S.wizPollTimer) clearInterval(S.wizPollTimer);
      S.wizPollTimer = setInterval(async () => {
        if (!S.wizJobId) return;
        try {
          const j = await apiGet(`/api/transfers/${S.wizJobId}`);
          renderTransferProgress(j);
          if (["completed", "failed", "cancelled"].includes(j.status)) {
            clearInterval(S.wizPollTimer);
            S.wizPollTimer = null;
          }
        } catch (_) {}
      }, 1500);
    } catch (ex) {
      toast(`Cannot start transfer: ${ex.message}`, "err");
    }
  }

  function renderTransferProgress(job) {
    const pct = Math.max(0, Math.min(100, job.overall_pct || 0));
    const remB = job.remaining_bytes != null ? job.remaining_bytes : Math.max(0, (job.planned_bytes || 0) - (job.transferred_bytes || 0));
    const remItems = job.remaining_items != null ? job.remaining_items : Math.max(0, (job.total_items || 0) - (job.completed_items || 0));
    $("wizOverallBar").style.width = `${pct}%`;
    $("wizOverallBar").textContent = `${pct.toFixed(1)}%`;
    $("wizProgPhase").textContent = job.phase || job.status;
    $("wizProgStats").textContent = `${job.completed_items} / ${job.total_items} items · ${remItems} left (${job.downloaded_items} downloaded, ${job.skipped_items} current, ${job.failed_items} errors)`;
    $("wizProgBytes").textContent = `${humanBytes(job.transferred_bytes)} / ${humanBytes(job.planned_bytes)} · ${humanBytes(remB)} remaining`;
    const swTxt = job.mirror_switches ? ` | Mirrors switched: ${job.mirror_switches}` : "";
    $("wizProgSpeed").textContent = `Speed: ${job.speed_bps > 0 ? humanBytes(job.speed_bps) + "/s" : "—"} | ETA: ${formatEta(job.eta_seconds)}${swTxt}`;

    if (job.current_item && job.status === "running") {
      $("wizCurrentItemBox").style.display = "block";
      $("wizCurrentName").textContent = job.current_item;
      const mEl = $("wizCurrentMirror");
      if (mEl) {
        if (job.current_mirror) {
          mEl.style.display = "inline";
          mEl.textContent = job.current_mirror;
        } else {
          mEl.style.display = "none";
        }
      }
      const itemRem = Math.max(0, (job.current_item_total || 0) - (job.current_item_bytes || 0));
      $("wizCurrentPct").textContent = `${(job.current_item_pct || 0).toFixed(1)}% (${humanBytes(job.current_item_bytes)} / ${humanBytes(job.current_item_total)}, ${humanBytes(itemRem)} left)`;
      $("wizCurrentBar").style.width = `${job.current_item_pct || 0}%`;
    } else {
      $("wizCurrentItemBox").style.display = "none";
    }

    $("wizProgItemsBody").innerHTML = (job.items || [])
      .map((it) => {
        const cls = it.status === "done" || it.status === "up_to_date" ? "ok" : it.status === "error" ? "err" : it.status === "downloading" ? "warn" : "";
        return `<tr><td><code>${esc(it.id)}</code></td><td><span class="chip ${cls}">${esc(it.status)}</span></td><td style="font-size:11.5px;color:var(--text-dim);">${esc(it.message || "")}</td></tr>`;
      })
      .join("");
    const logEl = $("wizProgLogs");
    logEl.textContent = (job.logs || []).join("\n");
    logEl.scrollTop = logEl.scrollHeight;

    const done = ["completed", "failed", "cancelled"].includes(job.status);
    $("btnWizCancel").style.display = done ? "none" : "inline-flex";
    $("btnWizDoneBrowse").style.display = done ? "inline-flex" : "none";
    const banner = $("wizCompleteBanner");
    if (job.status === "completed") {
      $("wizProgTitle").textContent = "✓ Everything Transferred & Ready!";
      banner.style.display = "block";
      banner.className = "notice-box success";
      banner.innerHTML = `<strong>Transfer Complete!</strong> Destination: <code>${esc(job.dest)}</code>. Includes Windows (<code>OKV-START-WINDOWS.cmd</code>), macOS (<code>OKV-START-MACOS.command</code>), Linux (<code>okv-start-linux.sh</code>), SQLite <code>vault.db</code>, and zero-install browser fallback (<code>index.html</code>). Reconnect this drive anytime to automatically receive updated repos. ${job.notification_sent ? "<em>(Desktop notification sent)</em>" : ""}`;
      $("tabBadgeWizard").style.display = "none";
    } else if (job.status === "failed") {
      $("wizProgTitle").textContent = "Transfer Failed";
      banner.style.display = "block";
      banner.className = "notice-box warn";
      banner.textContent = `Error: ${job.error || "Unknown error"}`;
    } else if (job.status === "cancelled") {
      $("wizProgTitle").textContent = "Transfer Cancelled (Resumable)";
      banner.style.display = "block";
      banner.className = "notice-box warn";
      banner.textContent = "Partial files (.part) were kept so your next transfer resumes seamlessly.";
    } else {
      $("wizProgTitle").textContent = "Transfer in Progress…";
      banner.style.display = "none";
    }
  }

  // -------------------- Live Transfer Monitor (Sticky Mini-Bar + Full Drives Panel) --------------------

  async function attachLatestTransfer() {
    if (!S.appMode) return;
    try {
      const res = await apiGet("/api/transfers");
      const jobs = res.jobs || [];
      if (!jobs.length) return;
      const chosen =
        (S.activeJobId && jobs.find((j) => j.id === S.activeJobId)) ||
        jobs.find((j) => j.status === "running") ||
        jobs[0];
      if (chosen) {
        S.activeJobId = chosen.id;
        S.activeJob = chosen;
        renderLiveTransferMonitor(chosen, true);
        ensureTransferPolling(chosen.status === "running");
      }
    } catch (_) {}
  }

  function ensureTransferPolling(shouldPoll) {
    if (!shouldPoll) {
      if (S.txPollTimer) {
        clearInterval(S.txPollTimer);
        S.txPollTimer = null;
      }
      return;
    }
    if (S.txPollTimer) return;
    S.txPollTimer = setInterval(async () => {
      if (!S.activeJobId) {
        ensureTransferPolling(false);
        return;
      }
      try {
        const j = await apiGet(`/api/transfers/${S.activeJobId}`);
        S.activeJob = j;
        renderLiveTransferMonitor(j, false);
        if (j.id === S.wizJobId) renderTransferProgress(j);
        if (j.status !== "running") {
          renderLiveTransferMonitor(j, true);
          ensureTransferPolling(false);
          if (S.activeTab === "drives") refreshDrivesView();
        }
      } catch (_) {}
    }, 2000);
  }

  function renderLiveTransferMonitor(job, forceTable = false) {
    if (!job) return;
    const isRunning = job.status === "running";
    const planned = Math.max(job.planned_bytes || 0, job.transferred_bytes || 0);
    const transferred = job.transferred_bytes || 0;
    const remBytes = job.remaining_bytes != null ? job.remaining_bytes : Math.max(0, planned - transferred);
    const remItems = job.remaining_items != null ? job.remaining_items : Math.max(0, (job.total_items || 0) - (job.completed_items || 0));
    const pct = Math.max(0, Math.min(100, job.overall_pct != null ? job.overall_pct : planned > 0 ? (transferred / planned) * 100 : 0));
    const speedTxt = job.speed_bps > 0 ? `${humanBytes(job.speed_bps)}/s` : "—";
    const avgTxt = job.avg_speed_bps > 0 ? `${humanBytes(job.avg_speed_bps)}/s avg` : "";
    const etaTxt = formatEta(job.eta_seconds);

    // Sticky top mini-bar & nav badge across all tabs
    const strip = $("liveTransferStrip");
    const badge = $("tabBadgeTx");
    if (strip) {
      if (isRunning) {
        strip.classList.add("show");
        const via = job.current_mirror ? ` via <code>${esc(job.current_mirror)}</code>` : "";
        const cur = job.current_item ? `<strong>${esc(job.current_item)}</strong> (${(job.current_item_pct || 0).toFixed(0)}%)` : esc(job.phase || "syncing");
        $("liveTransferStripText").innerHTML =
          `<span class="chip ok">LIVE ${pct.toFixed(1)}%</span> ` +
          `<span>${cur}${via}</span> ` +
          `<span style="color:var(--text-dim);">· <strong>${esc(humanBytes(transferred))}</strong> done · <strong>${esc(humanBytes(remBytes))}</strong> left (${remItems} items) · ${esc(speedTxt)} · ETA ${esc(etaTxt)}</span>`;
        $("liveTransferStripFill").style.width = `${pct}%`;
      } else {
        strip.classList.remove("show");
      }
    }
    if (badge) {
      if (isRunning) {
        badge.style.display = "inline";
        badge.textContent = `${pct.toFixed(1)}%`;
      } else {
        badge.style.display = "none";
      }
    }

    // Full monitor panel on Drives tab
    const panel = $("liveTransferPanel");
    if (!panel) return;
    panel.style.display = "block";
    const stCls = job.status === "completed" ? "ok" : job.status === "failed" ? "err" : "warn";
    const chip = $("txStatusChip");
    chip.className = `chip ${stCls}`;
    chip.textContent = `${job.status} · ${pct.toFixed(1)}%`;
    $("txJobId").textContent = `job ${job.id}`;
    $("txDestLine").innerHTML = `Destination: <code>${esc(job.dest)}</code> · Phase: <strong>${esc(job.phase || job.status)}</strong>`;

    $("btnTxCancel").style.display = isRunning ? "inline-flex" : "none";
    $("btnTxResume").style.display = !isRunning && (job.status === "cancelled" || job.status === "failed" || remItems > 0) ? "inline-flex" : "none";
    $("btnTxRetryFailed").style.display = !isRunning && (job.failed_items || 0) > 0 ? "inline-flex" : "none";

    const onDiskB = job.already_on_disk_bytes || 0;
    const sessionB = job.session_downloaded_bytes != null ? job.session_downloaded_bytes : Math.max(0, transferred - onDiskB);
    const diskSub = job.disk_total_bytes
      ? `${humanBytes(job.disk_used_bytes)} used of ${humanBytes(job.disk_total_bytes)}`
      : "Destination disk";
    const diskVal = job.disk_free_bytes != null ? `${humanBytes(job.disk_free_bytes)}` : "—";

    $("txKpiGrid").innerHTML = `
      <div class="tx-kpi">
        <div class="tx-kpi-label">Transferred</div>
        <div class="tx-kpi-val" style="color:var(--success);">${esc(humanBytes(transferred))}</div>
        <div class="tx-kpi-sub">${pct.toFixed(1)}% of ${esc(humanBytes(planned))} (+${esc(humanBytes(sessionB))} this run)</div>
      </div>
      <div class="tx-kpi">
        <div class="tx-kpi-label">Remaining Left</div>
        <div class="tx-kpi-val" style="color:var(--accent);">${esc(humanBytes(remBytes))}</div>
        <div class="tx-kpi-sub">${remItems} of ${job.total_items} item${job.total_items === 1 ? "" : "s"} left${job.deferred_items ? ` · ${job.deferred_items} deferred` : ""}</div>
      </div>
      <div class="tx-kpi">
        <div class="tx-kpi-label">Items Completed</div>
        <div class="tx-kpi-val">${job.completed_items} / ${job.total_items}</div>
        <div class="tx-kpi-sub">${job.downloaded_items} new · ${job.skipped_items} verified · ${job.failed_items} errors</div>
      </div>
      <div class="tx-kpi">
        <div class="tx-kpi-label">Speed &amp; ETA</div>
        <div class="tx-kpi-val">${esc(speedTxt)}</div>
        <div class="tx-kpi-sub">ETA ${esc(etaTxt)}${avgTxt ? " · " + esc(avgTxt) : ""}</div>
      </div>
      <div class="tx-kpi">
        <div class="tx-kpi-label">Drive Free Space</div>
        <div class="tx-kpi-val">${esc(diskVal)}</div>
        <div class="tx-kpi-sub">${esc(diskSub)}</div>
      </div>
    `;

    const pctDisk = planned > 0 ? Math.min(100, (onDiskB / planned) * 100) : 0;
    const pctSess = planned > 0 ? Math.min(100 - pctDisk, (Math.max(0, transferred - onDiskB) / planned) * 100) : pct;
    $("txBarDisk").style.width = `${pctDisk.toFixed(2)}%`;
    $("txBarSession").style.width = `${pctSess.toFixed(2)}%`;
    $("txBarLabel").textContent = `${humanBytes(transferred)} transferred  •  ${humanBytes(remBytes)} remaining  (${pct.toFixed(1)}%)`;
    $("txMirrorSwitchCount").textContent = `Auto mirror switches: ${job.mirror_switches || 0}`;

    const actCard = $("txActiveCard");
    if (isRunning && job.current_item) {
      actCard.style.display = "block";
      const curObj = (job.items || []).find((x) => x.id === job.current_item);
      $("txActiveName").textContent = curObj ? `${curObj.name} (${curObj.id})` : job.current_item;
      const mChip = $("txActiveMirror");
      if (job.current_mirror) {
        mChip.style.display = "inline";
        mChip.textContent = `mirror: ${job.current_mirror}` + (job.current_item_switches ? ` (switch #${job.current_item_switches})` : "");
      } else {
        mChip.style.display = "none";
      }
      const cDone = job.current_item_bytes || 0;
      const cTot = job.current_item_total || 0;
      const cRem = job.current_item_remaining != null ? job.current_item_remaining : Math.max(0, cTot - cDone);
      const cPct = Math.max(0, Math.min(100, job.current_item_pct || 0));
      $("txActiveSpeed").textContent = `${cPct.toFixed(1)}% · ${speedTxt}`;
      $("txActiveBytes").textContent = `${humanBytes(cDone)} done / ${humanBytes(cTot)} total · ${humanBytes(cRem)} left`;
      $("txActiveBar").style.width = `${cPct}%`;
    } else {
      actCard.style.display = "none";
    }

    const slow = job.slow_mirrors || [];
    const slowWrap = $("txSlowMirrorsWrap");
    if (slow.length) {
      slowWrap.style.display = "block";
      $("txSlowMirrorsChips").innerHTML = slow
        .map((m) => {
          const detail = m.reason === "slow" ? `${humanBytes(m.last_bps)}/s` : m.reason;
          const mins = Math.max(1, Math.round((m.remaining_seconds || 0) / 60));
          return `<span class="chip warn" title="Deprioritized for ~${mins} min (strikes: ${m.strikes})">${esc(m.host)} (${esc(detail)})</span>`;
        })
        .join("");
    } else {
      slowWrap.style.display = "none";
    }

    // Update filter pill counts + table (throttled during high-rate SSE bursts)
    const now = Date.now();
    if (forceTable || now - S.txLastTableRender >= 600) {
      S.txLastTableRender = now;
      renderTxItemsTable(job);
    }

    const logEl = $("txLogsBox");
    if (logEl) {
      const atBottom = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 48;
      logEl.textContent = (job.logs || []).join("\n");
      if (atBottom || forceTable) logEl.scrollTop = logEl.scrollHeight;
    }
  }

  function renderTxItemsTable(job) {
    const items = job.items || [];
    const isAct = (s) => s === "downloading" || s === "verifying" || s === "resolving";
    const isDone = (s) => s === "done" || s === "up_to_date" || s === "warning";
    const isRem = (s) => s === "queued" || s === "deferred" || isAct(s);
    const isErr = (s) => s === "error";

    const counts = {
      all: items.length,
      active: items.filter((i) => isAct(i.status)).length,
      transferred: items.filter((i) => isDone(i.status)).length,
      remaining: items.filter((i) => isRem(i.status)).length,
      errors: items.filter((i) => isErr(i.status)).length,
    };
    const labels = { all: "All", active: "Active", transferred: "Transferred", remaining: "Remaining", errors: "Errors" };
    document.querySelectorAll("#txFilterPills .tx-pill").forEach((btn) => {
      const k = btn.dataset.txFilter;
      btn.classList.toggle("active", k === S.txFilter);
      btn.textContent = `${labels[k] || k} (${counts[k] ?? 0})`;
    });

    const q = (S.txSearch || "").toLowerCase().trim();
    const filtered = items.filter((it) => {
      if (S.txFilter === "active" && !isAct(it.status)) return false;
      if (S.txFilter === "transferred" && !isDone(it.status)) return false;
      if (S.txFilter === "remaining" && !isRem(it.status)) return false;
      if (S.txFilter === "errors" && !isErr(it.status)) return false;
      if (q && !`${it.id} ${it.name} ${it.category} ${it.status} ${it.mirror || ""} ${it.message || ""}`.toLowerCase().includes(q)) return false;
      return true;
    });
    // Float active items to the top in All/Remaining views so current progress is immediately visible
    const orderRank = (s) => (isAct(s) ? 0 : s === "error" ? 1 : s === "queued" ? 2 : s === "deferred" ? 3 : 4);
    const ordered = S.txFilter === "all" || S.txFilter === "remaining"
      ? [...filtered].sort((a, b) => orderRank(a.status) - orderRank(b.status))
      : filtered;

    $("txItemsBody").innerHTML = ordered.length
      ? ordered
          .map((it) => {
            const cls = isDone(it.status) ? "ok" : isErr(it.status) ? "err" : isAct(it.status) || it.status === "deferred" ? "warn" : "";
            const tot = it.size_bytes || 0;
            const tr = it.transferred_bytes != null ? it.transferred_bytes : isDone(it.status) ? tot : 0;
            const rm = it.remaining_bytes != null ? it.remaining_bytes : Math.max(0, tot - tr);
            const mir = it.mirror ? `<code style="font-size:10.8px;">${esc(it.mirror)}</code>` : `<span style="color:var(--text-muted);">—</span>`;
            return `
            <tr>
              <td><strong>${esc(it.name)}</strong><br><code style="font-size:10.5px;color:var(--text-muted);">${esc(it.id)} · ${esc(it.category)}</code></td>
              <td><span class="chip ${cls}">${esc(it.status)}</span></td>
              <td class="tx-num">${esc(humanBytes(tr))}</td>
              <td class="tx-num" style="color:${rm > 0 ? "var(--accent)" : "var(--text-muted)"};">${esc(humanBytes(rm))}</td>
              <td class="tx-num">${esc(humanBytes(tot))}</td>
              <td>${mir}</td>
              <td style="font-size:11.4px;color:var(--text-dim);">${esc(it.message || "")}</td>
            </tr>`;
          })
          .join("")
      : `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:18px;">No items in this filter.</td></tr>`;
  }

  // -------------------- Drives & Auto-Sync View --------------------

  async function refreshDrivesView() {
    if (!S.appMode) return;
    try {
      const [dbSt, kSt, drRes, jobsRes] = await Promise.all([
        apiGet("/api/db/status"),
        apiGet("/api/kiwix/status"),
        apiGet("/api/drives"),
        apiGet("/api/transfers"),
      ]);
      S.boot.db_installed = dbSt.installed;
      updateDbModePill();
      $("dbStatusText").innerHTML = dbSt.installed
        ? `<strong>Installed</strong> at <code>${esc(dbSt.db_path)}</code> (${humanBytes(dbSt.meta.db_size_bytes)}) · ${dbSt.meta.entry_count} entries, ${dbSt.meta.link_count} links, ${dbSt.meta.relation_count} relations, ${dbSt.meta.skill_count ?? 0} AI skills, ${dbSt.meta.local_doc_count} local docs indexed.`
        : `<strong>Not installed.</strong> Currently searching <code>catalog.yaml</code> directly. Click below to install SQLite FTS5 <code>vault.db</code> for instant BM25 search, relation graphs, AI skills &amp; local document indexing.`;

      $("kiwixStatusText").innerHTML = kSt.running
        ? `<strong style="color:var(--success);">Running</strong> on <a href="${esc(kSt.url)}" target="_blank">${esc(kSt.url)}</a> serving ${kSt.zim_count} ZIM file(s).`
        : `${kSt.installed ? "Binary ready" : "Not installed yet"} · ${kSt.zim_count} <code>.zim</code> file(s) found in active vault.`;
      $("btnKiwixStop").style.display = kSt.running ? "inline-flex" : "none";
      $("lnkKiwixOpen").style.display = kSt.running ? "inline-flex" : "none";
      if (kSt.url) $("lnkKiwixOpen").href = kSt.url;

      const vaults = drRes.connected_vaults || [];
      const blankDrives = drRes.blank_drives || [];
      let htmlParts = [];
      if (!vaults.length) {
        htmlParts.push(`<div class="notice-box" style="margin-bottom:10px;">No existing OKV vault drives detected yet. Plug in a configured USB/SSD drive or run the <a href="#wizard" id="lnkGoWiz">Drive Setup Wizard</a>.</div>`);
      } else {
        const cards = await Promise.all(
          vaults.map(async (v) => {
            let plan = null;
            try { plan = await apiGet(`/api/drives/sync-plan?path=${encodeURIComponent(v.vault_path)}`); } catch (_) {}
            const c = plan ? plan.counts : null;
            const b = plan ? plan.budget : null;
            const totAct = c ? c.total_actions : 0;
            const capVal = b && b.max_allocation_gb ? b.max_allocation_gb : "";
            const budgetLine = b
              ? `Allocation: <strong>${esc(b.usable_free_human)}</strong> usable (${esc(b.free_human)} free − ${esc(b.reserved_headroom_human)} reserve${b.max_allocation_gb ? ` · cap ${b.max_allocation_gb} GB` : ""})`
              : "";
            const breakdownChips = c
              ? `<div class="chip-row" style="margin-top:6px;">
                  <span class="chip ok">${c.up_to_date} current</span>
                  ${c.repairs ? `<span class="chip warn">P1: ${c.repairs} missing repair(s)</span>` : ""}
                  ${c.updates ? `<span class="chip warn">P1: ${c.updates} update(s)</span>` : ""}
                  ${(c.model_upgrades + c.runtimes) ? `<span class="chip ai">P2: ${c.model_upgrades + c.runtimes} AI/runtime upgrade(s)${c.models_removed ? ` (frees ${esc(plan.reclaimed_model_human || "")} by removing ${c.models_removed} old)` : ""}</span>` : ""}
                  ${c.new_items ? `<span class="chip tier">P3: ${c.new_items} new repo item(s)</span>` : ""}
                  ${c.skipped_over_budget ? `<span class="chip">${c.skipped_over_budget} skipped (over cap/space)</span>` : ""}
                </div>`
              : "";
            const previewList = plan && plan.actions && plan.actions.length
              ? `<div style="margin-top:8px;font-size:11.6px;color:var(--text-dim);">${plan.actions.slice(0, 8).map((a) => {
                  const reps = (a.replaces_ids && a.replaces_ids.length) ? a.replaces_ids.join(", ") : (a.replaces_id || "");
                  return `<code>${esc(a.id)}</code> [${esc(a.action)}${reps ? " → replaces " + esc(reps) + (a.reclaimed_human ? " (frees " + esc(a.reclaimed_human) + ")" : "") : ""}${a.swap_mode === "prune_before_download" ? ", tight-swap" : ""}] (${esc(a.size_human)})`;
                }).join(" &nbsp;|&nbsp; ")}${plan.actions.length > 8 ? ` &nbsp;+ ${plan.actions.length - 8} more` : ""}</div>`
              : "";
            return `
            <div class="card" style="background:var(--bg-elev);margin-bottom:10px;">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:8px;">
                <div>
                  <strong>${esc(v.drive_name || v.vault_path)}</strong> <code>${esc(v.vault_path)}</code>
                  <div style="font-size:12px;color:var(--text-dim);margin-top:2px;">
                    ${budgetLine || `${v.downloaded_count} files recorded`}
                    ${v.last_synced_at ? ` · Last synced: ${esc(v.last_synced_at.slice(0, 16).replace("T", " "))}` : ""}
                  </div>
                  ${breakdownChips}
                </div>
                <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                  ${totAct > 0 ? `<button class="btn btn-sm btn-success" data-smart-sync-vault="${esc(v.vault_path)}">Smart Sync (${totAct} · ${esc(plan.total_download_human)})</button>` : `<span class="chip ok">✓ Reconciled &amp; Up to Date</span>`}
                  <button class="btn btn-sm" data-verify-vault="${esc(v.vault_path)}">Verify Hashes</button>
                  <button class="btn btn-sm" data-clean-vault="${esc(v.vault_path)}" title="Remove orphaned .part files &amp; untracked superseded datasets">Clean Orphans</button>
                  <button class="btn btn-sm" data-stage-vault="${esc(v.vault_path)}">Refresh Win/macOS/Linux Bundle</button>
                </div>
              </div>
              ${previewList}
              <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:9px;padding-top:8px;border-top:1px solid var(--border);font-size:11.6px;color:var(--text-dim);">
                <span>Per-drive GB cap:</span>
                <input type="number" min="0" step="1" class="input" data-cap-input="${esc(v.vault_path)}" value="${esc(capVal)}" placeholder="Auto (5% headroom)" style="width:140px;padding:3px 7px;font-size:11.6px;">
                <button class="btn btn-sm" data-save-cap-vault="${esc(v.vault_path)}">Save Cap</button>
                <span style="color:var(--text-muted);">Priority: 1) Repairs &amp; Updates → 2) AI Models &amp; Runtimes → 3) New Repo Items</span>
              </div>
            </div>`;
          })
        );
        htmlParts.push(cards.join(""));
      }
      if (blankDrives.length) {
        htmlParts.push(
          blankDrives.map((bd) => `
            <div class="notice-box" style="margin-bottom:8px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
              <div><strong>New Blank Drive Detected:</strong> ${esc(bd.name)} (${esc(bd.free_human)} free · ${esc(bd.filesystem)}) — untouched until you set it up.</div>
              <button class="btn btn-sm btn-primary" data-setup-blank-drive="${esc(bd.suggested_vault_path || bd.path)}">Set Up in Wizard →</button>
            </div>`).join("")
        );
      }
      $("connectedVaultsList").innerHTML = htmlParts.join("");
      const l = $("lnkGoWiz");
      if (l) l.onclick = (e) => { e.preventDefault(); switchTab("wizard"); };

      const jobs = jobsRes.jobs || [];
      if (jobs.length) {
        const target =
          (S.activeJobId && jobs.find((j) => j.id === S.activeJobId)) ||
          jobs.find((j) => j.status === "running") ||
          jobs[0];
        if (target) {
          S.activeJobId = target.id;
          S.activeJob = target;
          renderLiveTransferMonitor(target, true);
          ensureTransferPolling(target.status === "running");
        }
      }
      $("recentJobsList").innerHTML = jobs.length
        ? jobs
            .map((j) => {
              const remB = j.remaining_bytes != null ? j.remaining_bytes : Math.max(0, (j.planned_bytes || 0) - (j.transferred_bytes || 0));
              const selCls = j.id === S.activeJobId ? "active" : "";
              return `<div class="job-row-clickable ${selCls}" data-select-job="${esc(j.id)}">
                <span><code>${esc(j.id)}</code> → <strong>${esc(j.dest)}</strong> · ${esc(humanBytes(j.transferred_bytes || 0))} done, ${esc(humanBytes(remB))} left (${j.downloaded_items} new, ${j.skipped_items} current, ${j.failed_items} errors)</span>
                <span class="chip ${j.status === "completed" ? "ok" : j.status === "failed" ? "err" : "warn"}">${esc(j.status)} (${j.overall_pct}%)</span>
              </div>`;
            })
            .join("")
        : "No transfers yet this session.";
    } catch (ex) {
      toast(`Failed to load drives status: ${ex.message}`, "err");
    }
  }

  // -------------------- Offline AI Agent & Per-Model Custom Skills --------------------

  function populateAiProfiles(profiles) {
    S.aiProfiles = profiles || [];
    const sel = $("aiProfileSelect");
    if (!sel || !S.aiProfiles.length) return;
    sel.innerHTML = S.aiProfiles
      .map((p) => `<option value="${esc(p.id)}">${esc(p.label)} — ${p.total_skill_count ?? p.kit_item_count ?? "?"} skills</option>`)
      .join("");
    if (S.aiProfiles.some((p) => p.id === S.aiActiveProfile)) {
      sel.value = S.aiActiveProfile;
    } else {
      S.aiActiveProfile = S.aiProfiles[0].id;
    }
    renderAiProfileCard();
  }

  function renderAiProfileCard() {
    const p = S.aiProfiles.find((x) => x.id === S.aiActiveProfile);
    if (!p) return;
    const totalSk = p.total_skill_count ?? (p.kit_item_count || 0);
    $("aiSkillBadgeCount").textContent = String(totalSk);
    $("aiProfileCard").innerHTML = `
      <div><strong>Tier:</strong> <span class="chip ai">${esc(p.tier.toUpperCase())}</span> &nbsp; <strong>Params:</strong> ${p.params_b}B &nbsp; <strong>RAM:</strong> ~${p.ram_gb} GB</div>
      <div style="margin-top:4px;"><strong>Context:</strong> ${Number(p.context_tokens).toLocaleString()} tok &nbsp;|&nbsp; <strong>Skill budget:</strong> ${Number(p.skill_budget_chars).toLocaleString()} chars (~${p.estimated_skill_budget_tokens} tok)</div>
      <div><strong>Tool protocol:</strong> <code>${esc(p.tool_protocol)}</code> &nbsp;|&nbsp; <strong>Max hops:</strong> ${p.max_tool_hops} &nbsp;|&nbsp; <strong>Read-only SQL:</strong> ${p.allow_sql ? "✓ Yes" : "Compact only"}</div>
      <div style="margin-top:4px;"><strong>Provisioned Skills:</strong> ${p.kit_item_count ?? "?"} item + ${p.domain_skill_count ?? "?"} domain + ${p.database_skill_count ?? "?"} database = <strong>${totalSk}</strong> (${esc(p.kit_label || "kit")})</div>
      <div style="color:var(--text-muted);margin-top:3px;">${esc(p.description || "")}</div>
    `;
  }

  function renderPinnedSkills() {
    const arr = [...S.aiPinnedSkills];
    $("aiPinnedCount").textContent = String(arr.length);
    $("btnClearPinnedSkills").style.display = arr.length ? "inline-flex" : "none";
    $("aiPinnedChips").innerHTML = arr.length
      ? arr.map((sid) => `<span class="chip ai" style="cursor:pointer;" data-unpin-skill="${esc(sid)}" title="Click to unpin">${esc(sid)} ×</span>`).join("")
      : `<span style="color:var(--text-muted);font-size:11.2px;">Auto-routed per prompt</span>`;
  }

  function buildFallbackSkillsForProfile(prof) {
    const kit = prof.default_kit;
    const scoped = kit ? S.allItems.filter((it) => (it.tiers || []).includes(kit) || it.id === prof.id) : S.allItems;
    const cats = [...new Set(scoped.map((i) => i.category))];
    const dbs = [
      { skill_id: "db-sqlite-vault", kind: "database", name: "SQLite FTS5 Vault Database (vault.db)", category: "database", format: "database", safety_level: "standard", triggers: ["sqlite", "fts5", "sql", "search", "cadence"], active_prompt: "Query vault.db via search_vault, get_entry_details, pull_links, get_cadence_metrics" + (prof.allow_sql ? ", query_vault_sql." : ".") },
      { skill_id: "db-kiwix-zim", kind: "database", name: `Kiwix ZIM Full-Text Search (${scoped.filter((x) => x.format_norm === "zim").length} ZIMs)`, category: "database", format: "database", safety_level: "standard", triggers: ["zim", "kiwix", "article", "wikipedia"], active_prompt: "Search inside downloaded .zim archives via kiwix-serve Xapian index." },
      { skill_id: "db-local-documents", kind: "database", name: "Local Vault Documents (documents_fts)", category: "database", format: "database", safety_level: "standard", triggers: ["local", "file", "pdf", "markdown"], active_prompt: "Search local .md/.txt/.html/.pdf files on the drive." },
      { skill_id: "db-export-dossier", kind: "database", name: "Dossier & Link Exporter (PDF / PNG / SVG / aria2)", category: "database", format: "database", safety_level: "standard", triggers: ["export", "pdf", "png", "svg", "links"], active_prompt: "Generate clickable PDF, PNG image, SVG, CSV, JSON or aria2c files." },
    ];
    const doms = cats.map((c) => {
      const cnt = scoped.filter((x) => x.category === c).length;
      return { skill_id: `domain-${c}`, kind: "domain", name: `${(S.boot.categories && S.boot.categories[c]) || c} Domain Guide (${cnt})`, category: c, format: "domain", safety_level: c === "medical" ? "high" : "standard", triggers: [c], active_prompt: `Domain guide covering ${cnt} ${c} source(s) provisioned for ${prof.label}.` };
    });
    const items = scoped.map((it) => ({
      skill_id: `item-${it.id}`,
      kind: "item",
      entry_id: it.id,
      name: it.name,
      category: it.category,
      format: it.format_norm,
      size_human: it.size_human,
      snapshot: it.latest_snapshot,
      safety_level: it.category === "medical" || it.id === "zimgit-water" || it.id === "usda-2015" ? "high" : "standard",
      triggers: (it.tags || []).slice(0, 10),
      active_prompt: `[SKILL:${it.id}] ${it.name} (${it.size_human}, ${it.format_norm}, snap ${it.latest_snapshot}, avg ${it.avg_label}). ${it.notes || ""}`,
    }));
    return { model_profile: prof, counts: { total: dbs.length + doms.length + items.length, item: items.length, domain: doms.length, database: dbs.length }, skills: [...dbs, ...doms, ...items] };
  }

  async function openSkillsBrowser() {
    openModal("skillsModal");
    $("skillsListPane").innerHTML = `<div style="padding:16px;color:var(--text-dim);">Loading custom skills…</div>`;
    if (S.appMode) {
      $("btnModalBuildSkills").style.display = "inline-flex";
      try {
        S.aiSkillsPack = await apiGet(`/api/ai/skills?model=${encodeURIComponent(S.aiActiveProfile)}`);
      } catch (ex) {
        $("skillsListPane").innerHTML = `<div style="padding:14px;color:var(--danger);">${esc(ex.message)}</div>`;
        return;
      }
    } else {
      const prof = S.aiProfiles.find((p) => p.id === S.aiActiveProfile) || S.aiProfiles[0];
      S.aiSkillsPack = buildFallbackSkillsForProfile(prof);
    }
    const pk = S.aiSkillsPack;
    $("skillsModalTitle").textContent = `Custom Skills — ${pk.model_profile.label}`;
    $("skillsModalSub").textContent = `${pk.counts.total} skills (${pk.counts.item} item + ${pk.counts.domain} domain + ${pk.counts.database} database) · Budget ${pk.model_profile.skill_budget_chars} chars · Protocol: ${pk.model_profile.tool_protocol}`;
    renderSkillsList();
  }

  function renderSkillsList() {
    if (!S.aiSkillsPack) return;
    const q = ($("skillsSearchInput").value || "").toLowerCase().trim();
    const kf = $("skillsKindFilter").value;
    const list = (S.aiSkillsPack.skills || []).filter((s) => {
      if (kf && s.kind !== kf) return false;
      if (q && !`${s.skill_id} ${s.name} ${s.category} ${(s.triggers || []).join(" ")}`.toLowerCase().includes(q)) return false;
      return true;
    });
    $("skillsListPane").innerHTML = list.length
      ? list
          .map((s) => {
            const pinned = S.aiPinnedSkills.has(s.skill_id);
            const kCls = s.kind === "database" ? "tier" : s.kind === "domain" ? "ok" : "";
            return `
            <div class="skill-row" data-inspect-skill="${esc(s.skill_id)}">
              <div style="min-width:0;">
                <div><strong>${esc(s.skill_id)}</strong> <span class="chip ${kCls}">${esc(s.kind)}</span>${s.safety_level === "high" ? ` <span class="chip warn">safety</span>` : ""}</div>
                <div style="font-size:11px;color:var(--text-dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(s.name)}</div>
              </div>
              <button class="btn btn-sm ${pinned ? "btn-primary" : ""}" data-toggle-pin="${esc(s.skill_id)}">${pinned ? "Pinned" : "Pin"}</button>
            </div>`;
          })
          .join("")
      : `<div style="padding:16px;color:var(--text-muted);">No skills match your filter.</div>`;
  }

  async function inspectSkillDetail(skillId) {
    const pane = $("skillDetailPane");
    document.querySelectorAll(".skill-row").forEach((r) => r.classList.toggle("active", r.dataset.inspectSkill === skillId));
    let sk = S.aiSkillsPack && S.aiSkillsPack.skills.find((x) => x.skill_id === skillId);
    if (S.appMode) {
      try {
        const res = await apiGet(`/api/ai/skills/${encodeURIComponent(skillId)}?model=${encodeURIComponent(S.aiActiveProfile)}`);
        sk = res.skill;
      } catch (_) {}
    }
    if (!sk) return;
    const recipes = (sk.tool_recipes || [])
      .map((r) => `<li><code>${esc(r.tool)}</code> — ${esc(r.when)}<br><code>${esc(JSON.stringify(r.args || r.command))}</code></li>`)
      .join("");
    pane.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;margin-bottom:8px;">
        <div>
          <strong style="font-size:13.5px;">${esc(sk.name)}</strong><br>
          <code style="font-size:11px;color:var(--accent);">${esc(sk.skill_id)}</code> · <span class="chip">${esc(sk.kind)}</span> · <span class="chip">${esc(sk.safety_level)}</span>
        </div>
        ${sk.entry_id ? `<button class="btn btn-sm" data-open="${esc(sk.entry_id)}">Open Item →</button>` : ""}
      </div>
      <div style="margin-bottom:8px;"><strong>Triggers:</strong> <div class="chip-row" style="margin-top:3px;">${(sk.triggers || []).map((t) => `<span class="chip">${esc(t)}</span>`).join("")}</div></div>
      ${sk.safety_note ? `<div class="notice-box ${sk.safety_level === "high" ? "warn" : ""}" style="font-size:11.4px;margin-bottom:8px;">${esc(sk.safety_note)}</div>` : ""}
      <div style="margin-bottom:8px;"><strong>Active Model-Fitted Prompt (${(sk.active_prompt || "").length} chars):</strong><pre class="log-box" style="margin-top:4px;max-height:140px;">${esc(sk.active_prompt || "")}</pre></div>
      ${recipes ? `<div style="margin-bottom:8px;"><strong>Executable Tool Recipes:</strong><ul style="margin:4px 0 0;padding-left:16px;font-size:11.3px;">${recipes}</ul></div>` : ""}
      ${sk.sql_recipe ? `<div style="margin-bottom:8px;"><strong>SQLite Read-Only Recipe:</strong><pre class="log-box" style="margin-top:4px;">${esc(sk.sql_recipe)}</pre></div>` : ""}
      ${sk.skill_md ? `<details><summary style="cursor:pointer;color:var(--accent);font-weight:600;">View full SKILL.md</summary><pre class="log-box" style="margin-top:6px;max-height:220px;">${esc(sk.skill_md)}</pre></details>` : ""}
    `;
  }

  async function refreshAiStatus() {
    if (!S.appMode) {
      if (S.boot && S.boot.ai_profiles && !S.aiProfiles.length) {
        populateAiProfiles(S.boot.ai_profiles);
      }
      renderPinnedSkills();
      return;
    }
    $("btnBuildSkillsPack").style.display = "inline-flex";
    try {
      const st = await apiGet("/api/ai/status");
      if (st.profiles && st.profiles.length) populateAiProfiles(st.profiles);
      renderPinnedSkills();
      const packCnt = (st.materialized_skill_packs || []).length;
      $("aiStatusBox").innerHTML = `
        <div>Engine (<code>llama-server</code>): <strong style="color:${st.llama_server_installed ? "var(--success)" : "var(--warn)"};">${st.llama_server_installed ? "Installed" : "Not downloaded"}</strong></div>
        <div>Status: <strong style="color:${st.running ? "var(--success)" : "var(--text-dim)"};">${st.running ? "Running" : "Stopped (DB Agent active)"}</strong></div>
        <div>Ollama: <strong>${st.ollama_available ? "Yes" : "No"}</strong> · Disk skill packs: <strong>${packCnt}</strong></div>
      `;
      const sel = $("aiModelSelect");
      if (st.models && st.models.length) {
        sel.innerHTML = st.models.map((m) => `<option value="${esc(m.path)}" data-profile="${esc(m.profile_id || "")}">${esc(m.name)} (${esc(m.size_human)} · ${esc(m.tier || m.backend)})</option>`).join("");
      } else {
        sel.innerHTML = `<option value="">No .gguf found (skill-routed DB agent active)</option>`;
      }
      $("btnAiStop").style.display = st.running ? "inline-flex" : "none";
    } catch (_) {}
  }

  async function sendChat(overridePrompt = null) {
    const input = $("chatInput");
    const prompt = (overridePrompt != null ? overridePrompt : input.value).trim();
    if (!prompt) return;
    input.value = "";
    appendChatMsg("user", prompt);

    if (!S.appMode) {
      const prof = S.aiProfiles.find((p) => p.id === S.aiActiveProfile) || { id: "llm-gemma3-270m-gguf", label: "2 GB Kit", default_kit: 2, tier: "tiny", skill_budget_chars: 1800 };
      const scoped = prof.default_kit ? S.allItems.filter((it) => (it.tiers || []).includes(prof.default_kit) || it.id === prof.id) : S.allItems;
      const terms = prompt.toLowerCase().split(/\W+/).filter((w) => w.length >= 3);
      const hits = scoped
        .map((it) => {
          const blob = `${it.id} ${it.name} ${it.category} ${it.notes} ${(it.tags || []).join(" ")}`.toLowerCase();
          const sc = terms.reduce((a, t) => a + (blob.includes(t) ? 1 : 0), 0) + (S.aiPinnedSkills.has(`item-${it.id}`) ? 20 : 0);
          return { it, sc };
        })
        .filter((x) => x.sc > 0)
        .sort((a, b) => b.sc - a.sc)
        .slice(0, 6)
        .map((x) => x.it);
      const fakeSkills = hits.slice(0, 3).map((h) => ({ skill_id: `item-${h.id}`, kind: "item", score: 10, chars_used: 140 }));
      const reply = hits.length
        ? `Browser Fallback Skill Preview (${prof.label} · ${hits.length} scoped matches):\n\n` +
          hits.map((h) => `• ${h.name} [${h.id}] — ${h.size_human}, snapshot ${h.latest_snapshot} (avg update: ${h.avg_label})`).join("\n") +
          `\n\nInstall the standalone Windows/Linux app to run full local tool-calling & GGUF inference via llama.cpp.`
        : `No matches inside ${prof.label} scope. Switch to "Full Catalog Agent" or install the standalone app.`;
      appendChatMsg("ai", reply, { citations: hits, activated_skills: fakeSkills, model_profile: prof });
      return;
    }

    const thinking = appendChatMsg("ai", "Routing custom model skills & executing vault tools…");
    try {
      const res = await apiPost("/api/ai/chat", {
        prompt,
        history: S.chatHistory.slice(-8),
        model: $("aiModelSelect").value || null,
        model_profile: S.aiActiveProfile,
        pinned_skills: [...S.aiPinnedSkills],
        use_rag: $("aiUseRag").checked,
        execute_tools: $("aiExecTools").checked,
      });
      thinking.remove();
      appendChatMsg("ai", res.reply, res);
      S.chatHistory.push({ role: "user", content: prompt }, { role: "assistant", content: res.reply });
    } catch (ex) {
      thinking.textContent = `AI error: ${ex.message}`;
    }
  }

  function appendChatMsg(role, text, meta = {}) {
    const box = $("chatMessages");
    const div = document.createElement("div");
    div.className = `msg ${role}`;
    const body = document.createElement("div");
    body.textContent = text;
    div.appendChild(body);

    const mm = meta.multimodal;
    if (mm && (mm.images || []).length) {
      const strip = document.createElement("div");
      strip.style.cssText = "display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;";
      strip.innerHTML = mm.images.slice(0, 6).map((im) => {
        const srcUrl = im.preview_url || (/^https?:\/\//i.test(im.path_or_url || "") ? im.path_or_url : `/api/images/file/${encodeURI(im.path_or_url || "")}`);
        return `<a href="${esc(im.article_url || srcUrl)}" target="_blank" rel="noopener" style="width:96px;background:var(--bg-elev);border:1px solid var(--border);border-radius:6px;overflow:hidden;text-decoration:none;color:inherit;">
          <img src="${esc(srcUrl)}" alt="${esc(im.title || "")}" loading="lazy" style="width:96px;height:68px;object-fit:cover;display:block;background:#0b1020;">
          <div style="padding:3px 5px;font-size:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(im.title || "Image")}</div>
        </a>`;
      }).join("");
      div.appendChild(strip);
    }

    const exportsList = meta.exports || [];
    if (exportsList.length) {
      const eb = document.createElement("div");
      eb.className = "export-bar";
      eb.innerHTML = exportsList
        .map((x) => `<a class="btn btn-sm btn-success" href="${esc(x.download_url)}" download="${esc(x.filename)}">⬇ Download ${esc(x.format.toUpperCase())} (${esc(x.size_human)}, ${x.item_count} items)</a>`)
        .join("");
      div.appendChild(eb);
    }

    const actSkills = meta.activated_skills || [];
    const tCalls = meta.tool_calls || [];
    if (actSkills.length || tCalls.length) {
      const tb = document.createElement("div");
      tb.className = "trace-bar";
      const sb = meta.skill_budget;
      const mp = meta.model_profile;
      const headLine =
        `${meta.backend ? `<code>${esc(meta.backend)}</code> · ` : ""}` +
        `${mp ? `${esc(mp.id)} (${esc(mp.tier)})` : ""}` +
        `${sb ? ` · budget ${sb.used_chars}/${sb.budget_chars}c (${sb.budget_pct}%)` : ""}`;
      let html = `<div>${headLine}</div>`;
      if (actSkills.length) {
        html += `<details><summary>Activated custom skills (${actSkills.length})</summary>` +
          actSkills.map((s) => `<div class="trace-item">[${s.score ?? "—"}] <strong>${esc(s.skill_id)}</strong> (${esc(s.kind)}, ${s.chars_used ?? "?"}c)${s.reasons ? " — " + esc(s.reasons.join("; ")) : ""}</div>`).join("") +
          `</details>`;
      }
      if (tCalls.length) {
        html += `<details><summary>Database tool calls executed (${tCalls.length})</summary>` +
          tCalls.map((t) => `<div class="trace-item">${t.ok ? "✓" : "✕"} <strong>${esc(t.tool)}</strong>(${esc(JSON.stringify(t.arguments))}) → ${esc(t.preview || t.error || "")} <em>[${t.elapsed_ms} ms]</em></div>`).join("") +
          `</details>`;
      }
      tb.innerHTML = html;
      div.appendChild(tb);
    }

    const citations = meta.citations || [];
    if (citations.length) {
      const cwrap = document.createElement("div");
      cwrap.className = "citations";
      cwrap.innerHTML = citations
        .map((c) => `<button class="chip" style="cursor:pointer;" data-open="${esc(c.id)}">↗ ${esc(c.id)} (${esc(c.size_human || "")})</button>`)
        .join("");
      div.appendChild(cwrap);
    }
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
    return div;
  }

  // -------------------- Event Bindings --------------------

  function bindEvents() {
    $("btnTheme").onclick = toggleTheme;
    $("brandHome").onclick = () => switchTab(S.appMode ? "search" : "overview");

    document.querySelectorAll(".nav-tab").forEach((btn) => {
      btn.onclick = () => switchTab(btn.dataset.tab);
    });

    // Global delegated clicks
    document.addEventListener("click", async (e) => {
      const openEl = e.target.closest("[data-open]");
      if (openEl) {
        openDetail(openEl.dataset.open);
        return;
      }
      const copyEl = e.target.closest("[data-copy-url]");
      if (copyEl) {
        copyText(copyEl.dataset.copyUrl, "URL copied");
        return;
      }
      const catEl = e.target.closest("[data-jump-cat]");
      if (catEl) {
        $("fCategory").value = catEl.dataset.jumpCat;
        switchTab("search");
        runSearch();
        return;
      }
      const expEl = e.target.closest("[data-export]");
      if (expEl) {
        triggerExport(expEl.dataset.export);
        return;
      }
      const closeModal = e.target.closest("[data-close-modal]");
      if (closeModal) {
        closeOverlays();
        return;
      }
      const drvEl = e.target.closest("[data-drive-idx]");
      if (drvEl) {
        S.wizSelectedDrive = S.wizDrives[Number(drvEl.dataset.driveIdx)];
        $("wizDestInput").value = S.wizSelectedDrive.suggested_vault_path;
        document.querySelectorAll(".drive-card").forEach((c) => c.classList.remove("selected"));
        drvEl.classList.add("selected");
        return;
      }
      const simEl = e.target.closest("[data-sim-gb]");
      if (simEl) {
        $("wizSimGb").value = simEl.dataset.simGb;
        document.querySelectorAll(".drive-card").forEach((c) => c.classList.remove("selected"));
        simEl.classList.add("selected");
        return;
      }
      const kitEl = e.target.closest("[data-wiz-kit]");
      if (kitEl) {
        applyWizardKit(Number(kitEl.dataset.wizKit));
        return;
      }
      const smartSyncBtn = e.target.closest("[data-smart-sync-vault]");
      if (smartSyncBtn) {
        const vp = smartSyncBtn.dataset.smartSyncVault;
        try {
          const res = await apiPost("/api/drives/sync", { path: vp });
          if (res.up_to_date || !res.job) {
            toast("Drive is already reconciled & up to date!", "ok");
          } else {
            S.activeJobId = res.job.id;
            S.activeJob = res.job;
            renderLiveTransferMonitor(res.job, true);
            ensureTransferPolling(true);
            toast(`Started smart sync (${res.plan.counts.total_actions} item(s)) on ${vp}`, "ok");
          }
          refreshDrivesView();
        } catch (ex) { toast(ex.message, "err"); }
        return;
      }
      const capBtn = e.target.closest("[data-save-cap-vault]");
      if (capBtn) {
        const vp = capBtn.dataset.saveCapVault;
        const inp = document.querySelector(`[data-cap-input="${CSS.escape(vp)}"]`);
        const raw = inp ? inp.value.trim() : "";
        try {
          await apiPost("/api/drives/settings", { path: vp, max_allocation_gb: raw ? Number(raw) : null });
          toast(raw ? `Saved ${raw} GB allocation cap for ${vp}` : `Cleared cap (using 5% headroom) for ${vp}`, "ok");
          refreshDrivesView();
        } catch (ex) { toast(ex.message, "err"); }
        return;
      }
      const blankBtn = e.target.closest("[data-setup-blank-drive]");
      if (blankBtn) {
        const destPath = blankBtn.dataset.setupBlankDrive;
        switchTab("wizard");
        setTimeout(() => {
          if (destPath && $("wizDestInput")) $("wizDestInput").value = destPath;
        }, 120);
        return;
      }
      const updBtn = e.target.closest("[data-update-vault]");
      if (updBtn) {
        const vp = updBtn.dataset.updateVault;
        const ids = updBtn.dataset.updateIds.split(",").filter(Boolean);
        try {
          const res = await apiPost("/api/transfers/start", { dest: vp, entry_ids: ids, include_win_linux_runtimes: false, prune: true, verify: true });
          S.wizJobId = res.job.id;
          switchTab("wizard");
          setWizardStep(4);
          renderTransferProgress(res.job);
        } catch (ex) { toast(ex.message, "err"); }
        return;
      }
      const verBtn = e.target.closest("[data-verify-vault]");
      if (verBtn) {
        toast("Verifying checksums on drive…");
        try {
          const r = await apiPost("/api/drives/verify", { path: verBtn.dataset.verifyVault });
          toast(r.ok ? `All ${r.checked} file(s) verified OK!` : `${r.bad} of ${r.checked} file(s) failed/missing!`, r.ok ? "ok" : "err");
        } catch (ex) { toast(ex.message, "err"); }
        return;
      }
      const cleanBtn = e.target.closest("[data-clean-vault]");
      if (cleanBtn) {
        toast("Scanning for orphaned .part & superseded files…");
        try {
          const r = await apiPost("/api/drives/clean", { path: cleanBtn.dataset.cleanVault });
          toast(
            r.removed_count > 0
              ? `Cleaned ${r.removed_count} orphaned file(s) — ${r.reclaimed_human} reclaimed!`
              : "Drive is already clean — no orphaned files found.",
            "ok"
          );
          refreshDrivesView();
        } catch (ex) { toast(ex.message, "err"); }
        return;
      }
      const stgBtn = e.target.closest("[data-stage-vault]");
      if (stgBtn) {
        try {
          await apiPost("/api/drives/stage", { dest: stgBtn.dataset.stageVault });
          toast("Refreshed Windows, macOS & Linux launchers, vault.db, custom AI skills & browser fallback!", "ok");
        } catch (ex) { toast(ex.message, "err"); }
        return;
      }
      const txFilterBtn = e.target.closest("[data-tx-filter]");
      if (txFilterBtn) {
        S.txFilter = txFilterBtn.dataset.txFilter;
        if (S.activeJob) renderTxItemsTable(S.activeJob);
        return;
      }
      const selJobEl = e.target.closest("[data-select-job]");
      if (selJobEl) {
        try {
          const j = await apiGet(`/api/transfers/${selJobEl.dataset.selectJob}`);
          S.activeJobId = j.id;
          S.activeJob = j;
          renderLiveTransferMonitor(j, true);
          document.querySelectorAll("[data-select-job]").forEach((el) => el.classList.toggle("active", el.dataset.selectJob === j.id));
          ensureTransferPolling(j.status === "running");
        } catch (ex) { toast(ex.message, "err"); }
        return;
      }
      const pinBtn = e.target.closest("[data-toggle-pin]");
      if (pinBtn) {
        e.stopPropagation();
        const sid = pinBtn.dataset.togglePin;
        if (S.aiPinnedSkills.has(sid)) S.aiPinnedSkills.delete(sid);
        else S.aiPinnedSkills.add(sid);
        renderPinnedSkills();
        renderSkillsList();
        return;
      }
      const unpinEl = e.target.closest("[data-unpin-skill]");
      if (unpinEl) {
        S.aiPinnedSkills.delete(unpinEl.dataset.unpinSkill);
        renderPinnedSkills();
        renderSkillsList();
        return;
      }
      const inspEl = e.target.closest("[data-inspect-skill]");
      if (inspEl) {
        inspectSkillDetail(inspEl.dataset.inspectSkill);
        return;
      }
      const sampleEl = e.target.closest("[data-ai-prompt]");
      if (sampleEl) {
        sendChat(sampleEl.dataset.aiPrompt);
        return;
      }
    });

    // Checkboxes
    document.addEventListener("change", (e) => {
      if (e.target.classList.contains("entry-chk")) {
        const id = e.target.dataset.id;
        if (e.target.checked) S.selectedIds.add(id);
        else S.selectedIds.delete(id);
        const card = e.target.closest(".entry-card");
        if (card) card.classList.toggle("selected", e.target.checked);
        updateSelectionUI();
      } else if (e.target.classList.contains("wiz-item-chk")) {
        const id = e.target.dataset.id;
        if (e.target.checked) S.wizIds.add(id);
        else S.wizIds.delete(id);
        S.wizKit = null;
        recalcWizardFit();
      }
    });

    // Search inputs
    $("qInput").addEventListener("input", () => {
      clearTimeout(S.searchTimer);
      S.searchTimer = setTimeout(runSearch, 140);
    });
    $("qClear").onclick = () => { $("qInput").value = ""; runSearch(); };
    ["fCategory", "fTier", "fFormat", "fLicense", "fCadence", "fMaxGb", "fSort", "fDownloadable", "fLocalOnly", "searchModeSelect"].forEach((id) => {
      $(id).addEventListener("change", runSearch);
    });
    $("btnResetFilters").onclick = () => {
      $("qInput").value = "";
      ["fCategory", "fTier", "fFormat", "fLicense", "fCadence", "fMaxGb"].forEach((id) => { $(id).value = ""; });
      $("fSort").value = "relevance";
      $("fDownloadable").checked = false;
      $("fLocalOnly").checked = false;
      runSearch();
    };

    $("btnSelectVisible").onclick = () => {
      S.filteredItems.forEach((i) => S.selectedIds.add(i.id));
      renderResultsGrid(S.filteredItems);
      updateSelectionUI();
    };
    $("btnClearSelection").onclick = () => {
      S.selectedIds.clear();
      renderResultsGrid(S.filteredItems);
      updateSelectionUI();
    };
    $("btnSendToWizard").onclick = () => {
      S.wizIds = new Set(S.selectedIds);
      S.wizKit = null;
      switchTab("wizard");
      setWizardStep(2);
    };

    // Overlays
    $("backdrop").onclick = closeOverlays;
    $("btnCloseDrawer").onclick = closeOverlays;
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeOverlays(); });

    // Links modal
    $("btnPullLinks").onclick = openLinksModal;
    $("linksTypeFilter").onchange = renderLinksModalText;
    $("btnCopyAllLinks").onclick = () => copyText($("linksTextarea").value, "Copied extracted URLs!");
    $("btnDownloadLinksTxt").onclick = () => downloadBlob(new Blob([$("linksTextarea").value], { type: "text/plain" }), "okv-links.txt");
    $("btnDownloadAria2").onclick = () => triggerExport("aria2", S.linksItems);

    // Upgrade modal & banner
    $("btnShowUpgradeModal").onclick = () => openModal("upgradeModal");
    $("btnGetApp").onclick = () => openModal("upgradeModal");
    $("btnDrivesGetApp").onclick = () => openModal("upgradeModal");
    $("lnkWizardGetApp").onclick = (e) => { e.preventDefault(); openModal("upgradeModal"); };
    $("btnDismissUpgrade").onclick = () => {
      $("upgradeBanner").style.display = "none";
      sessionStorage.setItem("okv_dismiss_upgrade", "1");
    };

    // Alert strip
    $("btnAlertClose").onclick = () => $("alertStrip").classList.remove("show");
    $("btnAlertAction").onclick = () => {
      const target = $("btnAlertAction").dataset.alertTarget || "drives";
      const blankPath = $("btnAlertAction").dataset.blankDrivePath || "";
      $("alertStrip").classList.remove("show");
      switchTab(target);
      if (target === "wizard" && blankPath) {
        setTimeout(() => {
          if ($("wizDestInput")) $("wizDestInput").value = blankPath;
        }, 120);
      }
    };

    // Cadence table filters & live sync
    $("cadFilterInput").oninput = renderCadenceTable;
    $("cadSourceFilter").onchange = renderCadenceTable;
    $("btnLiveSyncCatalog").onclick = async () => {
      const btn = $("btnLiveSyncCatalog");
      btn.disabled = true;
      btn.textContent = "Checking all publishers…";
      try {
        const r = await apiPost("/api/sync-catalog", { workers: 10 });
        toast(`Live check complete! ${r.changes.length} repo(s) updated to latest version.`, "ok");
        location.reload();
      } catch (ex) {
        toast(`Live sync failed: ${ex.message}`, "err");
      } finally {
        btn.disabled = false;
        btn.textContent = "Check & Sync Catalog Live";
      }
    };

    // Header browser picker & quick DB install
    $("btnOpenBrowser").onclick = async () => {
      const b = $("browserSelect").value;
      try {
        await apiPost("/api/open-browser", { browser: b, url: window.location.href });
        toast(`Opened in ${b}`, "ok");
      } catch (ex) { toast(ex.message, "err"); }
    };
    const buildDbAction = async () => {
      toast("Building SQLite FTS5 vault.db…");
      try {
        const r = await apiPost("/api/db/build", {});
        S.boot.db_installed = true;
        updateDbModePill();
        toast(`vault.db ready (${r.stats.entries} entries, ${r.stats.links} links, ${humanBytes(r.stats.db_size_bytes)})`, "ok");
        if (S.activeTab === "drives") refreshDrivesView();
        runSearch();
      } catch (ex) { toast(ex.message, "err"); }
    };
    $("btnDbQuick").onclick = buildDbAction;
    $("btnDbBuild").onclick = buildDbAction;
    $("btnDbRemove").onclick = async () => {
      await apiPost("/api/db/remove", {});
      S.boot.db_installed = false;
      updateDbModePill();
      toast("Removed vault.db. Switched to Direct catalog search.", "warn");
      refreshDrivesView();
      runSearch();
    };

    // Wizard navigation
    document.querySelectorAll(".step-pill").forEach((p) => {
      p.onclick = () => {
        const target = Number(p.dataset.step);
        if (target < 4 || S.wizJobId) setWizardStep(target);
      };
    });
    $("btnRefreshDrives").onclick = loadWizardDrives;
    $("btnSkipWizard").onclick = async () => {
      if (S.appMode) { try { await apiPost("/api/config", { first_run_complete: true }); } catch (_) {} }
      $("tabBadgeWizard").style.display = "none";
      switchTab("search");
    };
    $("btnWizNext1").onclick = () => setWizardStep(2);
    $("btnWizBack2").onclick = () => setWizardStep(1);
    $("btnWizNext2").onclick = () => setWizardStep(3);
    $("btnWizBack3").onclick = () => setWizardStep(2);
    $("wizIncludeRuntimes").onchange = () => { renderWizardItems(); recalcWizardFit(); };
    if ($("wizIncludeMacRuntimes")) $("wizIncludeMacRuntimes").onchange = () => { renderWizardItems(); recalcWizardFit(); };
    $("wizItemFilter").oninput = renderWizardItems;
    $("wizCatFilter").onchange = renderWizardItems;
    $("wizItemSort").onchange = renderWizardItems;
    $("btnWizClearItems").onclick = () => { S.wizIds.clear(); S.wizKit = null; renderWizardItems(); recalcWizardFit(); };
    $("btnWizAutoTrim").onclick = autoTrimWizardToFit;
    $("btnWizStart").onclick = () => startWizardTransfer({});
    $("btnWizDryRun").onclick = () => startWizardTransfer({ dryRun: true });
    $("btnWizStageOnly").onclick = () => startWizardTransfer({ stageOnly: true });
    $("btnWizCancel").onclick = async () => {
      if (S.wizJobId) {
        await apiPost(`/api/transfers/${S.wizJobId}/cancel`, {});
        toast("Cancelling transfer…", "warn");
      }
    };
    $("btnWizDoneBrowse").onclick = () => { switchTab("search"); runSearch(); };

    // Sticky mini transfer bar & live transfer monitor controls
    if ($("btnMiniBarView")) {
      $("btnMiniBarView").onclick = () => {
        switchTab("drives");
        const p = $("liveTransferPanel");
        if (p) p.scrollIntoView({ behavior: "smooth", block: "start" });
      };
    }
    if ($("txItemSearch")) {
      $("txItemSearch").oninput = () => {
        S.txSearch = $("txItemSearch").value;
        if (S.activeJob) renderTxItemsTable(S.activeJob);
      };
    }
    if ($("btnTxRefresh")) {
      $("btnTxRefresh").onclick = () => attachLatestTransfer();
    }
    if ($("btnTxCancel")) {
      $("btnTxCancel").onclick = async () => {
        if (!S.activeJobId) return;
        await apiPost(`/api/transfers/${S.activeJobId}/cancel`, {});
        toast("Pausing/cancelling transfer… Partial .part files will resume automatically.", "warn");
      };
    }
    if ($("btnTxResume")) {
      $("btnTxResume").onclick = async () => {
        if (!S.activeJobId) return;
        try {
          const r = await apiPost(`/api/transfers/${S.activeJobId}/resume`, { failed_only: false });
          S.activeJobId = r.job.id;
          S.activeJob = r.job;
          renderLiveTransferMonitor(r.job, true);
          ensureTransferPolling(true);
          refreshDrivesView();
          toast(`Resumed transfer as job ${r.job.id}`, "ok");
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnTxRetryFailed")) {
      $("btnTxRetryFailed").onclick = async () => {
        if (!S.activeJobId) return;
        try {
          const r = await apiPost(`/api/transfers/${S.activeJobId}/resume`, { failed_only: true });
          S.activeJobId = r.job.id;
          S.activeJob = r.job;
          renderLiveTransferMonitor(r.job, true);
          ensureTransferPolling(true);
          refreshDrivesView();
          toast(`Retrying failed item(s) in job ${r.job.id}`, "ok");
        } catch (ex) { toast(ex.message, "err"); }
      };
    }

    // Drives & services
    $("btnRescanVaults").onclick = refreshDrivesView;
    $("btnSyncRemote").onclick = async () => {
      toast("Pulling latest catalog & status from GitHub…");
      try {
        const r = await apiPost("/api/drives/sync-remote", {});
        toast(`Updated: ${r.result.updated.join(", ") || "none"}`, "ok");
        refreshDrivesView();
      } catch (ex) { toast(ex.message, "err"); }
    };
    $("chkAutoPlugin").onchange = async (e) => {
      await apiPost("/api/config", { auto_update_on_plugin: e.target.checked });
      toast(`Auto-update on drive plug-in: ${e.target.checked ? "ON" : "OFF"}`, "ok");
    };
    $("btnKiwixStart").onclick = async () => {
      try { await apiPost("/api/kiwix/start", {}); toast("kiwix-serve started!", "ok"); refreshDrivesView(); }
      catch (ex) { toast(ex.message, "err"); }
    };
    $("btnKiwixStop").onclick = async () => {
      await apiPost("/api/kiwix/stop", {});
      toast("kiwix-serve stopped", "warn");
      refreshDrivesView();
    };
    $("btnShowAutostart").onclick = async () => {
      const info = await apiGet("/api/drives/autostart");
      const pre = $("autostartPreview");
      pre.style.display = "block";
      pre.textContent = `# Target: ${info.target_path}\n# ${info.instructions}\n\n${info.content}`;
    };
    $("btnInstallAutostart").onclick = async () => {
      try {
        const r = await apiPost("/api/drives/autostart/install", {});
        toast(`Installed watcher at ${r.installed_path}`, "ok");
        const pre = $("autostartPreview");
        pre.style.display = "block";
        pre.textContent = `Installed: ${r.installed_path}\n${r.instructions}`;
      } catch (ex) { toast(ex.message, "err"); }
    };

    // AI controls & custom skills
    $("aiProfileSelect").onchange = () => {
      S.aiActiveProfile = $("aiProfileSelect").value;
      S.aiPinnedSkills.clear();
      renderAiProfileCard();
      renderPinnedSkills();
    };
    $("aiModelSelect").onchange = () => {
      const opt = $("aiModelSelect").selectedOptions[0];
      if (opt && opt.dataset.profile && S.aiProfiles.some((p) => p.id === opt.dataset.profile)) {
        S.aiActiveProfile = opt.dataset.profile;
        $("aiProfileSelect").value = S.aiActiveProfile;
        renderAiProfileCard();
      }
    };
    $("btnOpenSkillsBrowser").onclick = openSkillsBrowser;
    $("skillsSearchInput").oninput = renderSkillsList;
    $("skillsKindFilter").onchange = renderSkillsList;
    $("btnClearPinnedSkills").onclick = () => { S.aiPinnedSkills.clear(); renderPinnedSkills(); renderSkillsList(); };
    const buildSkillsAction = async () => {
      toast(`Building SKILL.md pack for ${S.aiActiveProfile}…`);
      try {
        const r = await apiPost("/api/ai/skills/build", { model: S.aiActiveProfile });
        const pk = r.packs[0];
        toast(`Built ${pk.counts.total} custom skills (${pk.files_written} files) -> ${pk.out_dir}`, "ok");
        refreshAiStatus();
      } catch (ex) { toast(ex.message, "err"); }
    };
    $("btnBuildSkillsPack").onclick = buildSkillsAction;
    $("btnModalBuildSkills").onclick = buildSkillsAction;
    $("btnAiRefresh").onclick = refreshAiStatus;
    $("btnAiStart").onclick = async () => {
      toast("Starting local llama-server…");
      try {
        await apiPost("/api/ai/start", { model_path: $("aiModelSelect").value || null });
        toast("Local Offline AI server running!", "ok");
        refreshAiStatus();
      } catch (ex) { toast(ex.message, "err"); }
    };
    $("btnAiStop").onclick = async () => {
      await apiPost("/api/ai/stop", {});
      toast("Offline AI server stopped", "warn");
      refreshAiStatus();
    };
    $("btnChatSend").onclick = () => sendChat();
    $("chatInput").addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        sendChat();
      }
    });

    // Visual Search, Hermes Agent, Image Gen & PirateFace controls
    if ($("btnVisualRefresh")) $("btnVisualRefresh").onclick = refreshVisualHub;
    if ($("btnImgSearch")) $("btnImgSearch").onclick = runOfflineImageSearch;
    if ($("imgSearchInput")) {
      $("imgSearchInput").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); runOfflineImageSearch(); }
      });
    }
    if ($("btnImgIndex")) {
      $("btnImgIndex").onclick = async () => {
        if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
        toast("Indexing all vault images & paired texts into Vector DB…");
        try {
          const r = await apiPost("/api/vectors/index", { include_kiwix: false });
          toast(`Vector DB indexed: ${(r.image_vectors || 0).toLocaleString()} image vectors, ${(r.text_vectors || 0).toLocaleString()} text vectors (${r.elapsed_ms} ms)`, "ok");
          refreshVisualHub();
          if ($("vecStatusBar")) refreshVectorHub();
        } catch (ex) { toast(ex.message, "err"); }
      };
    }

    // Zero-LLM Multimodal Vector Search controls
    if ($("btnVecRefresh")) $("btnVecRefresh").onclick = refreshVectorHub;
    if ($("btnVecSearch")) $("btnVecSearch").onclick = runMultimodalVectorSearch;
    if ($("vecSearchInput")) {
      $("vecSearchInput").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); runMultimodalVectorSearch(); }
      });
    }
    document.querySelectorAll("[data-vec-q]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if ($("vecSearchInput")) $("vecSearchInput").value = btn.dataset.vecQ || "";
        runMultimodalVectorSearch();
      });
    });
    if ($("btnVecIndex")) {
      $("btnVecIndex").onclick = async () => {
        if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
        toast("Building dense vectors for ALL vault images, texts & audio…");
        try {
          const r = await apiPost("/api/vectors/index", { include_kiwix: false });
          toast(`Indexed ${(r.image_vectors || 0).toLocaleString()} image vectors + ${(r.text_vectors || 0).toLocaleString()} text/audio vectors in ${r.elapsed_ms} ms`, "ok");
          refreshVectorHub();
          if ($("vecSearchInput") && $("vecSearchInput").value.trim()) runMultimodalVectorSearch();
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnVecSpeak")) {
      $("btnVecSpeak").onclick = () => {
        const txt = (S.lastVecResult && S.lastVecResult.spoken_summary) || "";
        if (txt) speakOfflineTextInBrowser(txt);
      };
    }
    if ($("btnHermesSetup")) {
      $("btnHermesSetup").onclick = async () => {
        if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
        try {
          const r = await apiPost("/api/hermes/setup", {});
          toast(`Hermes Agent configured (${(r.skills || []).length} skills ready)`, "ok");
          refreshVisualHub();
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnHermesSelectModel")) {
      $("btnHermesSelectModel").onclick = async () => {
        if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
        const prompt = ($("hermesPromptInput").value || "").trim() || "detailed technical illustration";
        const fast = $("chkImgFast") && $("chkImgFast").checked ? "1" : "0";
        try {
          const r = await apiGet(`/api/images/select?prompt=${encodeURIComponent(prompt)}&fast=${fast}`);
          const sel = r.selected;
          $("hermesOutputBox").innerHTML = `
            <div><strong>Selected Best Model:</strong> ${esc(sel.name)} <span class="chip ${sel.ready ? "ok" : "warn"}">${sel.ready ? "Ready Offline" : "Missing: " + esc((sel.missing_components || []).join(", "))}</span></div>
            <div style="margin-top:4px;color:var(--text-dim);"><strong>Score:</strong> ${sel.score} · <strong>Reasons:</strong> ${esc((sel.reasons || []).join("; "))}</div>
            <div style="margin-top:4px;color:var(--text-dim);"><strong>Host:</strong> ${esc(r.hardware.ram_gb)} GB RAM, ${esc(r.hardware.cpu_threads)} threads, backend <code>${esc(r.hardware.recommended_backend)}</code></div>
            <pre class="log-box" style="margin-top:6px;max-height:95px;font-size:11px;">${esc((r.command_preview || []).join(" "))}</pre>`;
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnHermesGenImage")) {
      $("btnHermesGenImage").onclick = async () => {
        if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
        const prompt = ($("hermesPromptInput").value || "").trim();
        if (!prompt) { toast("Enter an image prompt first.", "warn"); return; }
        $("hermesOutputBox").innerHTML = `<em>Generating image offline with stable-diffusion.cpp…</em>`;
        try {
          const r = await apiPost("/api/images/generate", { prompt, prefer_speed: !!($("chkImgFast") && $("chkImgFast").checked) });
          $("hermesOutputBox").innerHTML = `
            <div><strong>Generated with ${esc(r.model_name)}</strong> (${r.width}×${r.height}, ${esc(r.size_human)})</div>
            <div style="margin-top:8px;"><img src="${esc(r.url)}" alt="${esc(prompt)}" style="max-width:100%;border-radius:6px;border:1px solid var(--border);"></div>`;
          toast("Offline image generated & indexed!", "ok");
        } catch (ex) {
          $("hermesOutputBox").innerHTML = `<span style="color:var(--danger);">${esc(ex.message)}</span>`;
        }
      };
    }
    if ($("btnHermesRun")) {
      $("btnHermesRun").onclick = async () => {
        if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
        const prompt = ($("hermesPromptInput").value || "").trim();
        if (!prompt) { toast("Enter a prompt for Hermes Agent.", "warn"); return; }
        $("hermesOutputBox").innerHTML = `<em>Hermes Agent routing offline image search, image-gen selector &amp; local tools…</em>`;
        try {
          const r = await apiPost("/api/hermes/run", { prompt, execute_generation: false });
          const acts = (r.actions || []).map((a) => `<span class="chip">${esc(a.tool)}</span>`).join(" ");
          $("hermesOutputBox").innerHTML = `
            <div style="margin-bottom:6px;">${acts}</div>
            <div style="white-space:pre-wrap;line-height:1.5;">${esc(r.answer || "")}</div>`;
          if (r.image_results && r.image_results.images && r.image_results.images.length) {
            renderImageSearchGrid(r.image_results);
          }
        } catch (ex) {
          $("hermesOutputBox").innerHTML = `<span style="color:var(--danger);">${esc(ex.message)}</span>`;
        }
      };
    }
    if ($("btnProvisionAgents")) {
      $("btnProvisionAgents").onclick = async () => {
        if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
        try {
          const r = await apiPost("/api/agents/provision", {});
          toast(`Provisioned ${r.souls_count} SOUL.md personas, ${r.skills_count} modular SKILL.md packs & MCP server!`, "ok");
          refreshVisualHub();
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("agentSkillTarget")) {
      $("agentSkillTarget").onchange = () => loadAgentSkills($("agentSkillTarget").value);
    }
    if ($("btnPreviewSoul")) {
      $("btnPreviewSoul").onclick = async () => {
        if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
        const tid = ($("subagentTemplateSelect") && $("subagentTemplateSelect").value) || "coordinator";
        try {
          const r = await apiGet(`/api/agents/soul/${encodeURIComponent(tid)}`);
          $("agentDetailOutput").innerHTML = `
            <div style="margin-bottom:5px;"><strong>SOUL.md — ${esc(r.name || tid)}</strong> <span class="chip">${esc(r.role || "")}</span></div>
            <pre class="log-box" style="max-height:130px;font-size:11px;white-space:pre-wrap;">${esc(r.soul_md || "")}</pre>`;
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnSpawnSubagent")) {
      $("btnSpawnSubagent").onclick = async () => {
        if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
        const template = ($("subagentTemplateSelect") && $("subagentTemplateSelect").value) || "home-automation";
        const name = ($("subagentNameInput") && $("subagentNameInput").value || "").trim() || null;
        const task = ($("subagentTaskInput") && $("subagentTaskInput").value || "").trim();
        try {
          const r = await apiPost("/api/agents/spawn", { template, name, task });
          const ag = r.agent || r;
          toast(`Spun up specialized sub-agent: ${ag.name} (${ag.agent_id})`, "ok");
          if ($("subagentNameInput")) $("subagentNameInput").value = "";
          $("agentDetailOutput").innerHTML = `
            <div><strong>Spawned:</strong> <code>${esc(ag.agent_id)}</code> (${esc(ag.name)})</div>
            <div style="margin-top:4px;color:var(--text-dim);"><strong>Scoped Skills:</strong> ${esc((ag.enabled_skills || []).join(", "))}</div>
            <div style="margin-top:4px;color:var(--text-dim);"><strong>Tool Allowlist:</strong> ${esc((ag.allowed_tools || []).join(", "))}</div>`;
          await refreshAgentOrchestrator(ag.agent_id);
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnCopyMcpConfig")) {
      $("btnCopyMcpConfig").onclick = async () => {
        if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
        try {
          const st = await apiGet("/api/agents/status");
          const cfgText = JSON.stringify(st.mcp_config || {}, null, 2);
          $("agentDetailOutput").innerHTML = `
            <div style="margin-bottom:4px;"><strong>Portable MCP stdio Config</strong> (<code>${esc(st.mcp_config_path || "ai/agents/mcp/mcp-config.json")}</code>)</div>
            <pre class="log-box" style="max-height:130px;font-size:10.8px;">${esc(cfgText)}</pre>`;
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(cfgText);
            toast("Copied MCP server config JSON to clipboard!", "ok");
          } else {
            toast("Displayed MCP server config JSON below.", "ok");
          }
        } catch (ex) { toast(ex.message, "err"); }
      };
    }
    if ($("btnPfRefresh")) $("btnPfRefresh").onclick = () => loadPirateFace(true);
    if ($("btnFmSearch")) $("btnFmSearch").onclick = runFieldManualSearch;
    if ($("fmSearchInput")) {
      $("fmSearchInput").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); runFieldManualSearch(); }
      });
    }

    // Connected-Drive Machine Setup & Error Debugger controls
    if ($("btnOnbRefresh")) $("btnOnbRefresh").onclick = refreshOnboardingView;
    if ($("btnOnbSelDefaults")) {
      $("btnOnbSelDefaults").onclick = () => {
        S.onbSelectedDeps.clear();
        const deps = (S.onbData && S.onbData.inspection && S.onbData.inspection.dependencies) || [];
        deps.forEach((d) => { if (d.default_selected) S.onbSelectedDeps.add(d.id); });
        renderOnboardingDeps();
      };
    }
    if ($("btnOnbSelAll")) {
      $("btnOnbSelAll").onclick = () => {
        const deps = (S.onbData && S.onbData.inspection && S.onbData.inspection.dependencies) || [];
        deps.forEach((d) => { if (d.installable) S.onbSelectedDeps.add(d.id); });
        renderOnboardingDeps();
      };
    }
    if ($("btnOnbSelNone")) {
      $("btnOnbSelNone").onclick = () => {
        S.onbSelectedDeps.clear();
        S.onbSelectedApps.clear();
        renderOnboardingDeps();
        renderOnboardingApps();
      };
    }
    if ($("onbAppsFilter")) $("onbAppsFilter").oninput = renderOnboardingApps;
    if ($("onbModelSelect")) $("onbModelSelect").onchange = updateOnboardingModelReasons;
    if ($("btnOnbDryRun")) $("btnOnbDryRun").onclick = () => runOnboardingInstall(true);
    if ($("btnOnbInstallOnly")) $("btnOnbInstallOnly").onclick = () => runOnboardingInstall(false);
    if ($("btnOnbLaunch")) $("btnOnbLaunch").onclick = runOnboardingLaunch;
    if ($("btnOnbOpenChat")) {
      $("btnOnbOpenChat").onclick = () => {
        switchTab(S.onbSelectedAgent === "visual-analyst" ? "visual" : "ai");
      };
    }
    if ($("btnOnbCopyDebug")) {
      $("btnOnbCopyDebug").onclick = async () => {
        const payload = JSON.stringify({
          inspection: S.onbData && S.onbData.inspection,
          recommendation: S.onbData && S.onbData.recommendation,
          last_run: S.onbLastRun || (S.onbData && S.onbData.last_diagnostics),
        }, null, 2);
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(payload);
            toast("Copied full system & error debug JSON to clipboard!", "ok");
            return;
          }
        } catch (_) {}
        downloadBlob(new Blob([payload], { type: "application/json" }), "okv-install-diagnostics.json");
        toast("Downloaded okv-install-diagnostics.json", "ok");
      };
    }
  }

  async function refreshVisualHub() {
    if (!S.appMode) {
      if ($("visualStatusBar")) {
        $("visualStatusBar").innerHTML = `<div class="notice-box warn" style="grid-column:1/-1;">Browser Fallback Mode: Run the local OKV app to toggle modular <code>SKILL.md</code> packs, spin up specialized <code>SOUL.md</code> sub-agents, use the MCP stdio server, run Offline Image Search &amp; Hermes Agent, and sync PirateFace live.</div>`;
      }
      return;
    }
    try {
      const [hSt, imgSt, agSt] = await Promise.all([
        apiGet("/api/hermes/status"),
        apiGet("/api/images/models"),
        apiGet("/api/agents/status").catch(() => null),
      ]);
      if ($("visualStatusBar")) {
        const soulsCnt = agSt ? (agSt.templates || []).length : 0;
        const skOn = agSt && agSt.skills ? agSt.skills.enabled_count : 0;
        const skTot = agSt && agSt.skills ? agSt.skills.total : 0;
        const actSubs = agSt && agSt.subagents ? (agSt.subagents.active_subagents || 0) : 0;
        const agCard = agSt
          ? `<div class="kpi"><div class="label">Agent Souls &amp; MCP</div><div class="val">${soulsCnt} Souls · ${skOn}/${skTot} ON</div><div class="sub">${actSubs} active sub-agent(s) · MCP stdio ${agSt.provisioned ? "ready" : "pending"}</div></div>`
          : "";
        $("visualStatusBar").innerHTML = `
          ${agCard}
          <div class="kpi"><div class="label">Hermes Agent</div><div class="val">${hSt.configured ? "Ready" : "Setup Needed"}</div><div class="sub">${(hSt.skills || []).length} SKILL.md packs · ${hSt.bundled ? "Source bundled" : "Built-in"}</div></div>
          <div class="kpi"><div class="label">Image-Gen Models</div><div class="val">${imgSt.ready_count} / ${(imgSt.models || []).length}</div><div class="sub">sd-cli: ${imgSt.sd_cli.installed ? esc(imgSt.sd_cli.primary.backend) : "installing"} · ${esc(imgSt.hardware.ram_gb)} GB RAM</div></div>
          <div class="kpi"><div class="label">Offline Image Search</div><div class="val">${imgSt.siglip2.weights_present ? "SigLIP2 + FTS5" : "FTS5 + Kiwix"}</div><div class="sub">Mode: ${esc(imgSt.siglip2.active_mode)}</div></div>`;
      }
      await refreshAgentOrchestrator();
      loadPirateFace(false);
    } catch (ex) {
      toast(`Failed to load Agents & Visual hub: ${ex.message}`, "err");
    }
  }

  async function refreshAgentOrchestrator(selectAgentId = null) {
    if (!S.appMode) return;
    try {
      const [agSt, subRes] = await Promise.all([
        apiGet("/api/agents/status"),
        apiGet("/api/agents/subagents"),
      ]);
      const templates = agSt.templates || [];
      if ($("subagentTemplateSelect") && templates.length) {
        const prev = $("subagentTemplateSelect").value;
        $("subagentTemplateSelect").innerHTML = templates
          .map((t) => `<option value="${esc(t.id)}">${esc(t.name)} (${(t.default_skills || []).length} skills)</option>`)
          .join("");
        if (prev && templates.some((t) => t.id === prev)) $("subagentTemplateSelect").value = prev;
        else if (templates.some((t) => t.id === "home-automation")) $("subagentTemplateSelect").value = "home-automation";
      }
      const subs = (subRes.agents || []).filter((a) => a.agent_id !== "coordinator");
      if ($("agentSkillTarget")) {
        const cur = selectAgentId || $("agentSkillTarget").value || "coordinator";
        const opts = [`<option value="coordinator">coordinator (Master)</option>`];
        subs.filter((s) => s.status === "active").forEach((s) => {
          opts.push(`<option value="${esc(s.agent_id)}">${esc(s.name)} [${esc(s.template)}]</option>`);
        });
        $("agentSkillTarget").innerHTML = opts.join("");
        if ([...$("agentSkillTarget").options].some((o) => o.value === cur)) {
          $("agentSkillTarget").value = cur;
        }
      }
      if ($("subagentsList")) {
        const activeSubs = subs.filter((s) => s.status === "active");
        $("subagentsList").innerHTML = activeSubs.length
          ? activeSubs.map((s) => `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;padding:5px 6px;border-bottom:1px solid var(--border);background:var(--bg-elev);border-radius:6px;margin-bottom:4px;">
                <div style="min-width:0;flex:1;">
                  <div><strong>${esc(s.name)}</strong> <span class="chip ok">${esc(s.template)}</span></div>
                  <div style="font-size:10.6px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(s.agent_id)} · ${(s.enabled_skills || []).length} skills · ${(s.allowed_tools || []).length} tools</div>
                </div>
                <div style="display:flex;gap:4px;flex-shrink:0;">
                  <button class="btn btn-sm" data-run-sub="${esc(s.agent_id)}" title="Run task with this specialized sub-agent">Run</button>
                  <button class="btn btn-sm" data-stop-sub="${esc(s.agent_id)}" title="Stop sub-agent">Stop</button>
                </div>
              </div>`).join("")
          : `<div style="color:var(--text-muted);padding:4px 0;">No specialized sub-agents active yet. Pick a <code>SOUL.md</code> role above and click <strong>+ Spin Up Sub-Agent</strong>.</div>`;

        $("subagentsList").querySelectorAll("[data-run-sub]").forEach((btn) => {
          btn.onclick = async () => {
            const aid = btn.getAttribute("data-run-sub");
            const task = ($("subagentTaskInput") && $("subagentTaskInput").value || "").trim()
              || window.prompt(`Enter task for sub-agent ${aid}:`, "Summarize your available offline vault resources and tools.");
            if (!task) return;
            $("agentDetailOutput").innerHTML = `<em>Running specialized sub-agent <code>${esc(aid)}</code>…</em>`;
            try {
              const res = await apiPost("/api/agents/run", { agent_id: aid, prompt: task });
              $("agentDetailOutput").innerHTML = `
                <div style="margin-bottom:5px;"><strong>${esc(res.name || aid)}</strong> <span class="chip">${esc(res.backend || "ok")}</span></div>
                <div style="white-space:pre-wrap;line-height:1.45;">${esc(res.answer || "")}</div>`;
            } catch (ex) {
              $("agentDetailOutput").innerHTML = `<span style="color:var(--danger);">${esc(ex.message)}</span>`;
            }
          };
        });
        $("subagentsList").querySelectorAll("[data-stop-sub]").forEach((btn) => {
          btn.onclick = async () => {
            const aid = btn.getAttribute("data-stop-sub");
            try {
              await apiPost("/api/agents/stop", { agent_id: aid });
              toast(`Stopped sub-agent ${aid}`, "warn");
              refreshAgentOrchestrator("coordinator");
            } catch (ex) { toast(ex.message, "err"); }
          };
        });
      }
      await loadAgentSkills(($("agentSkillTarget") && $("agentSkillTarget").value) || "coordinator");
    } catch (ex) {
      if ($("agentSkillsMatrix")) $("agentSkillsMatrix").innerHTML = `<span style="color:var(--danger);">${esc(ex.message)}</span>`;
    }
  }

  async function loadAgentSkills(agentId = "coordinator") {
    if (!S.appMode || !$("agentSkillsMatrix")) return;
    try {
      const res = await apiGet(`/api/agents/skills?agent_id=${encodeURIComponent(agentId)}`);
      const skills = res.skills || [];
      const enabledCnt = skills.filter((s) => s.enabled).length;
      if ($("agentSkillsSummary")) {
        $("agentSkillsSummary").textContent = `${enabledCnt} / ${skills.length} modular SKILL.md packs enabled for ${agentId}`;
      }
      const byDomain = {};
      skills.forEach((s) => { (byDomain[s.domain] = byDomain[s.domain] || []).push(s); });
      const html = Object.entries(byDomain).map(([dom, arr]) => `
        <div style="margin-bottom:8px;">
          <div style="font-size:10.8px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:var(--accent);margin-bottom:4px;">${esc(dom)}</div>
          ${arr.map((sk) => `
            <label style="display:flex;align-items:flex-start;gap:8px;padding:5px 7px;border:1px solid var(--border);border-radius:6px;margin-bottom:4px;cursor:pointer;background:${sk.enabled ? "var(--bg-elev)" : "transparent"};">
              <input type="checkbox" data-skill-toggle="${esc(sk.id)}" ${sk.enabled ? "checked" : ""} style="margin-top:3px;">
              <div style="flex:1;min-width:0;">
                <div style="font-weight:600;font-size:12px;">${esc(sk.name)} <code style="font-size:10.2px;color:var(--text-muted);">${esc(sk.id)}</code></div>
                <div style="font-size:10.8px;color:var(--text-dim);">Tools: ${esc((sk.recommended_tools || []).join(", "))}${(sk.software_ids || []).length ? ` · ${sk.software_ids.length} linked pkg(s)` : ""}</div>
              </div>
              <span class="chip ${sk.enabled ? "ok" : ""}" style="font-size:10px;">${sk.enabled ? "ON" : "OFF"}</span>
            </label>`).join("")}
        </div>`).join("");
      $("agentSkillsMatrix").innerHTML = html;
      $("agentSkillsMatrix").querySelectorAll("[data-skill-toggle]").forEach((cb) => {
        cb.onchange = async () => {
          const sid = cb.getAttribute("data-skill-toggle");
          const on = cb.checked;
          try {
            await apiPost("/api/agents/skills/toggle", { skill_id: sid, enabled: on, agent_id: agentId });
            toast(`Skill ${sid} -> ${on ? "ON" : "OFF"} (${agentId})`, on ? "ok" : "warn");
            loadAgentSkills(agentId);
          } catch (ex) {
            cb.checked = !on;
            toast(ex.message, "err");
          }
        };
      });
    } catch (ex) {
      $("agentSkillsMatrix").innerHTML = `<span style="color:var(--danger);">${esc(ex.message)}</span>`;
    }
  }

  async function loadPirateFace(refresh) {
    if (!S.appMode) return;
    try {
      const pf = await apiGet(`/api/pirateface${refresh ? "?refresh=1" : ""}`);
      if ($("pfMetaLine")) {
        const tot = pf.totals && pf.totals.listed ? ` · ${Number(pf.totals.listed).toLocaleString()} listed models` : "";
        $("pfMetaLine").textContent = `Source: ${pf.source || "live"} · Updated ${(pf.fetched_at || "").slice(0, 16).replace("T", " ")}${tot}`;
      }
      const renderList = (arr) =>
        (arr || []).length
          ? arr.map((m) => `
              <div style="padding:6px 0;border-bottom:1px solid var(--border);">
                <div><strong>#${m.rank || "?"}</strong> <a href="${esc(m.pirateface_url || "#")}" target="_blank" rel="noopener">${esc(m.repo_id)}</a></div>
                <div style="color:var(--text-dim);font-size:11px;">${m.seeders || 0} seeders · ${esc(m.size_human || "?")} · <span class="chip">${esc(m.ram_tier || "?")}</span></div>
              </div>`).join("")
          : `<div style="color:var(--text-muted);">No models loaded yet.</div>`;
      if ($("pfStockList")) $("pfStockList").innerHTML = renderList(pf.stock);
      if ($("pfUncensoredList")) $("pfUncensoredList").innerHTML = renderList(pf.uncensored);
      if (refresh) toast("Refreshed PirateFace Top Stock & Uncensored models!", "ok");
    } catch (ex) {
      if ($("pfStockList")) $("pfStockList").innerHTML = `<span style="color:var(--danger);">${esc(ex.message)}</span>`;
    }
  }

  function renderImageSearchGrid(res) {
    if ($("imgSearchSummary")) {
      const vecBadge = res.vector_search_used ? " · Vector DB: ON" : "";
      $("imgSearchSummary").textContent = `${res.count} offline image(s) for "${res.query}" · Indexed total: ${(res.indexed_stats && res.indexed_stats.total_images) || 0} (${(res.indexed_stats && res.indexed_stats.vector_count) || 0} vectors)${vecBadge} · Kiwix live: ${res.kiwix_live_used ? "yes" : "no"}`;
    }
    if (!$("imgSearchGrid")) return;
    $("imgSearchGrid").innerHTML = (res.images || []).length
      ? res.images.map((im) => {
          const isHttp = /^https?:\/\//i.test(im.path_or_url || "");
          const srcUrl = isHttp ? im.path_or_url : `/api/images/file/${encodeURI(im.path_or_url || "")}`;
          const linkUrl = im.article_url || srcUrl;
          const simBadge = im.vector_score ? ` · ${(im.vector_score * 100).toFixed(0)}%` : "";
          return `
            <a href="${esc(linkUrl)}" target="_blank" rel="noopener" style="display:block;background:var(--bg-elev);border:1px solid var(--border);border-radius:8px;overflow:hidden;text-decoration:none;color:inherit;">
              <div style="height:115px;background:#0b1020;display:flex;align-items:center;justify-content:center;overflow:hidden;">
                <img src="${esc(srcUrl)}" alt="${esc(im.title || "")}" loading="lazy" style="max-width:100%;max-height:115px;object-fit:contain;">
              </div>
              <div style="padding:6px 8px;">
                <div style="font-size:11.6px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(im.title || "Image")}</div>
                <div style="font-size:10.5px;color:var(--text-dim);">${esc(im.source_kind)}${simBadge} ${im.width ? `· ${im.width}×${im.height}` : ""}</div>
              </div>
            </a>`;
        }).join("")
      : `<div style="color:var(--text-muted);font-size:12px;">No matching offline images found. Try another term or click Index Vault Images.</div>`;
  }

  async function refreshVectorHub() {
    if (!$("vecStatusBar")) return;
    if (!S.appMode) {
      $("vecStatusBar").innerHTML = `<div class="notice-box warn" style="grid-column:1/-1;">Browser Fallback Mode: Run the local OKV app (<code>okv serve</code> or double-click your drive launcher) to search all vector-indexed offline images, paired manuals, audio tracks, and Piper TTS read-aloud with zero LLM required.</div>`;
      return;
    }
    try {
      const st = await apiGet("/api/vectors/status");
      const v = st.voice || {};
      const s2 = st.siglip2 || {};
      $("vecStatusBar").innerHTML = `
        <div class="kpi-card">
          <div class="kpi-label">Vector Engine (No LLM Needed)</div>
          <div class="kpi-val" style="font-size:15px;">${esc(st.vector_engine || "okv-dense-256")}</div>
          <div class="kpi-sub">Zero-dependency ${st.vector_dim || 256}d cosine + FTS5 · SigLIP2 ONNX: ${s2.weights_present ? (s2.ready ? "Active" : "Weights ready") : "Built-in active"}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Indexed Images</div>
          <div class="kpi-val">${(st.image_vectors || 0).toLocaleString()}</div>
          <div class="kpi-sub">${(st.total_images || 0).toLocaleString()} total in vault_images</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Indexed Texts &amp; Manuals</div>
          <div class="kpi-val">${(st.text_vectors || 0).toLocaleString()}</div>
          <div class="kpi-sub">Hesperian · Field Manuals · OpenStax · Cars · Homestead</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Audio &amp; Hear Tools</div>
          <div class="kpi-val" style="font-size:15px;">${v.tts_ready ? "Piper TTS Ready" : "Audio Ready"}</div>
          <div class="kpi-sub">${(st.audio_vectors || 0).toLocaleString()} indexed audio tracks · Whisper STT: ${v.stt_ready ? "Ready" : "Optional"}</div>
        </div>`;
      if ($("tabBadgeVectors")) {
        $("tabBadgeVectors").textContent = st.image_vectors > 0 ? `${st.image_vectors}` : "No-AI";
      }
      if (st.needs_index && $("vecSearchSummary")) {
        $("vecSearchSummary").innerHTML = `Vector index is empty. Click <strong>↻ Index All Images &amp; Texts</strong> above (takes a few seconds, zero AI model needed).`;
      }
    } catch (ex) {
      $("vecStatusBar").innerHTML = `<div class="notice-box err" style="grid-column:1/-1;">${esc(ex.message)}</div>`;
    }
  }

  async function speakOfflineTextInBrowser(text) {
    if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
    if (!text) return;
    toast("Synthesizing offline voice via Piper TTS…");
    try {
      const r = await apiPost("/api/voice/speak", { text: text.slice(0, 700) });
      if (!r.ok || !r.audio_url) {
        toast(r.error || "Piper TTS unavailable on this vault.", "warn");
        return;
      }
      if ($("vecAudioSummaryWrap")) $("vecAudioSummaryWrap").style.display = "block";
      if ($("vecSpokenText")) $("vecSpokenText").textContent = text;
      const player = $("vecVoicePlayer");
      if (player) {
        player.src = `${r.audio_url}?t=${Date.now()}`;
        player.style.display = "block";
        player.play().catch(() => {});
      }
      toast(`Spoken via ${r.voice || "Piper TTS"} (${r.size_human || ""})`, "ok");
    } catch (ex) {
      toast(ex.message, "err");
    }
  }

  async function runMultimodalVectorSearch() {
    if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
    const q = ($("vecSearchInput") && $("vecSearchInput").value || "").trim();
    if (!q) { toast("Enter a search topic first.", "warn"); return; }
    const src = $("vecSourceFilter") ? $("vecSourceFilter").value : "";
    if ($("vecSearchSummary")) $("vecSearchSummary").textContent = `Searching dense vectors for "${q}"…`;
    try {
      const res = await apiGet(`/api/vectors/search?q=${encodeURIComponent(q)}&source=${encodeURIComponent(src)}&limit=14`);
      S.lastVecResult = res;
      const c = res.counts || {};
      const cap = res.capabilities || {};
      if ($("vecImgCount")) $("vecImgCount").textContent = String(c.images || 0);
      if ($("vecTextCount")) $("vecTextCount").textContent = String(c.texts || 0);
      if ($("vecAudioCount")) $("vecAudioCount").textContent = String(c.audio || 0);
      if ($("vecSearchSummary")) {
        $("vecSearchSummary").textContent = `Found ${c.images || 0} image(s), ${c.texts || 0} relevant text(s), and ${c.audio || 0} audio track(s) for "${res.query}" in ${res.elapsed_ms || 0} ms · Engine: ${cap.vector_engine || "okv-dense-256"} · LLM Required: NO`;
      }
      if ($("btnVecSpeak")) {
        $("btnVecSpeak").style.display = (cap.voice_tts_ready && res.spoken_summary) ? "inline-flex" : "none";
      }
      if ($("vecAudioSummaryWrap") && res.spoken_summary) {
        $("vecAudioSummaryWrap").style.display = "block";
        if ($("vecSpokenText")) $("vecSpokenText").textContent = res.spoken_summary;
      }

      if ($("vecImagesGrid")) {
        $("vecImagesGrid").innerHTML = (res.images || []).length
          ? res.images.map((im) => {
              const srcUrl = im.preview_url || (/^https?:\/\//i.test(im.path_or_url || "") ? im.path_or_url : `/api/images/file/${encodeURI(im.path_or_url || "")}`);
              const linkUrl = im.article_url || srcUrl;
              const simPct = im.vector_score ? `${(im.vector_score * 100).toFixed(0)}%` : (im.match_mode || "match");
              const pairedHtml = (im.paired_texts || []).length
                ? `<div style="margin-top:5px;padding-top:4px;border-top:1px solid var(--border);font-size:10.3px;color:var(--text-dim);">
                     ${im.paired_texts.slice(0, 2).map((pt) => `<div style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${esc(pt.title)}">📖 ${esc(pt.title)}</div>`).join("")}
                   </div>`
                : "";
              return `
                <div style="background:var(--bg-elev);border:1px solid var(--border);border-radius:8px;overflow:hidden;display:flex;flex-direction:column;">
                  <a href="${esc(linkUrl)}" target="_blank" rel="noopener" style="height:125px;background:#0b1020;display:flex;align-items:center;justify-content:center;overflow:hidden;">
                    <img src="${esc(srcUrl)}" alt="${esc(im.title || "")}" loading="lazy" style="max-width:100%;max-height:125px;object-fit:contain;">
                  </a>
                  <div style="padding:7px 8px;">
                    <div style="font-size:11.6px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${esc(im.title || "")}">${esc(im.title || "Image")}</div>
                    <div style="font-size:10.5px;color:var(--text-dim);display:flex;justify-content:space-between;gap:4px;">
                      <span>${esc(im.source_kind || "local")}</span>
                      <span class="chip" style="padding:0 5px;font-size:10px;">${esc(simPct)}</span>
                    </div>
                    ${pairedHtml}
                  </div>
                </div>`;
            }).join("")
          : `<div style="color:var(--text-muted);font-size:12px;">No matching images yet. Click <strong>↻ Index All Images &amp; Texts</strong> or try another term.</div>`;
      }

      if ($("vecTextsList")) {
        $("vecTextsList").innerHTML = (res.texts || []).length
          ? res.texts.map((tx, idx) => {
              const simBadge = tx.vector_score ? `<span class="chip">${(tx.vector_score * 100).toFixed(0)}%</span>` : "";
              const openLink = tx.url && /^https?:\/\//i.test(tx.url)
                ? `<a href="${esc(tx.url)}" target="_blank" rel="noopener" class="btn btn-sm" style="padding:1px 6px;font-size:10.5px;">Open ↗</a>`
                : "";
              const speakBtn = cap.voice_tts_ready
                ? `<button class="btn btn-sm vec-read-btn" data-vec-read-idx="${idx}" style="padding:1px 6px;font-size:10.5px;" title="Read this excerpt aloud offline">🔊 Hear</button>`
                : "";
              const thumbStrip = (tx.paired_images || []).filter((pi) => pi.preview_url).length
                ? `<div style="display:flex;gap:6px;margin-top:5px;">
                    ${tx.paired_images.slice(0, 2).map((pi) => `<a href="${esc(pi.preview_url)}" target="_blank" rel="noopener" title="${esc(pi.title)}"><img src="${esc(pi.preview_url)}" loading="lazy" style="width:44px;height:44px;object-fit:cover;border-radius:4px;border:1px solid var(--border);"></a>`).join("")}
                   </div>`
                : "";
              return `
                <div style="padding:8px 0;border-bottom:1px solid var(--border);">
                  <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:6px;">
                    <div>
                      <strong>${esc(tx.title || "Untitled")}</strong>
                      <span class="chip">${esc(tx.source_kind || "text")}</span>
                      ${tx.collection ? `<span class="chip">${esc(tx.collection)}</span>` : ""}
                      ${simBadge}
                    </div>
                    <div style="display:flex;gap:4px;flex-shrink:0;">${speakBtn}${openLink}</div>
                  </div>
                  ${tx.snippet ? `<div style="color:var(--text-dim);margin-top:3px;line-height:1.45;">${esc(tx.snippet)}</div>` : ""}
                  <div style="font-size:10.8px;color:var(--text-muted);margin-top:3px;font-family:var(--mono);">${esc(tx.rel_path || "")} ${tx.size_human ? `· ${esc(tx.size_human)}` : ""}</div>
                  ${thumbStrip}
                </div>`;
            }).join("")
          : `<div style="color:var(--text-muted);font-size:12px;">No matching texts yet. Click <strong>↻ Index All Images &amp; Texts</strong> to index Hesperian, Field Manuals, OpenStax &amp; Curated Guides.</div>`;
        $("vecTextsList").querySelectorAll(".vec-read-btn").forEach((b) => {
          b.addEventListener("click", () => {
            const tx = (res.texts || [])[Number(b.dataset.vecReadIdx)];
            if (tx) speakOfflineTextInBrowser(`${tx.title}. ${tx.snippet || ""}`);
          });
        });
      }

      if ($("vecAudioList")) {
        $("vecAudioList").innerHTML = (res.audio || []).length
          ? res.audio.map((au) => `
              <div style="padding:7px 0;border-bottom:1px solid var(--border);">
                <div><strong>${esc(au.title || "Audio Track")}</strong> <span class="chip">${esc(au.collection || "audio")}</span> ${au.size_human ? `<span style="font-size:11px;color:var(--text-muted);">${esc(au.size_human)}</span>` : ""}</div>
                <div style="font-size:10.8px;color:var(--text-muted);font-family:var(--mono);margin:2px 0 4px;">${esc(au.rel_path || "")}</div>
                ${au.audio_url ? `<audio controls preload="none" src="${esc(au.audio_url)}" style="width:100%;height:32px;"></audio>` : ""}
              </div>`).join("")
          : `<div style="color:var(--text-muted);font-size:12px;">No matching audio tracks for this query.</div>`;
      }
    } catch (ex) {
      toast(ex.message, "err");
      if ($("vecSearchSummary")) $("vecSearchSummary").textContent = `Error: ${ex.message}`;
    }
  }

  async function runOfflineImageSearch() {
    if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
    const q = ($("imgSearchInput").value || "").trim();
    const src = $("imgSourceFilter") ? $("imgSourceFilter").value : "";
    try {
      const res = await apiGet(`/api/images/search?q=${encodeURIComponent(q)}&source=${encodeURIComponent(src)}&limit=16`);
      renderImageSearchGrid(res);
    } catch (ex) { toast(ex.message, "err"); }
  }

  async function runFieldManualSearch() {
    if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
    const q = ($("fmSearchInput").value || "").trim();
    try {
      const res = await apiGet(`/api/field-manuals/search?q=${encodeURIComponent(q)}&limit=15`);
      if ($("fmSearchSummary")) {
        $("fmSearchSummary").textContent = `${res.matched || 0} match(es) across ${(res.total_indexed || 0).toLocaleString()} publications · ZIM: ${res.zim_present ? "ready" : "pending"} · MD ZIP: ${res.md_zip_present ? "ready" : "pending"}`;
      }
      if ($("fmSearchResults")) {
        $("fmSearchResults").innerHTML = (res.results || []).length
          ? res.results.map((r) => `
              <div style="padding:6px 0;border-bottom:1px solid var(--border);">
                <div><strong>${esc(r.designation || r.id)}</strong> <span class="chip">${esc(r.branch || "?")}</span> <span class="chip">${esc(r.edition_date || "")}</span></div>
                <div>${esc(r.title)}</div>
                <div style="font-size:10.8px;color:var(--text-muted);">${esc(r.family)} / ${esc(r.group)}</div>
              </div>`).join("")
          : `<div style="color:var(--text-muted);">${esc(res.hint || "No matching field manuals.")}</div>`;
      }
    } catch (ex) { toast(ex.message, "err"); }
  }

  // ==================== CONNECTED-DRIVE MACHINE SETUP & ERROR DEBUGGER ====================

  async function checkOnboardingBadge() {
    if (!S.appMode || !$("tabBadgeOnboard")) return;
    try {
      const data = await apiGet("/api/onboarding/inspect");
      S.onbData = data;
      const c = (data.inspection && data.inspection.counts) || {};
      const attention = (c.error || 0) + (c.missing || 0);
      if (attention > 0) {
        $("tabBadgeOnboard").textContent = `${attention} check`;
        $("tabBadgeOnboard").className = c.error > 0 ? "badge err" : "badge warn";
        $("tabBadgeOnboard").style.display = "inline";
      } else {
        $("tabBadgeOnboard").textContent = "Ready";
        $("tabBadgeOnboard").className = "badge ok";
        $("tabBadgeOnboard").style.display = "inline";
      }
    } catch (_) {}
  }

  function renderOnboardingFallback() {
    if ($("onbFallbackNotice")) $("onbFallbackNotice").style.display = "block";
    if ($("onbVaultPathLine")) $("onbVaultPathLine").textContent = "Static browser preview — plug in your drive and run its launcher for live checks.";
    if ($("onbSystemCards")) {
      $("onbSystemCards").innerHTML = `
        <div class="kpi-card"><div class="kpi-label">1. Hardware &amp; OS Check</div><div class="kpi-val" style="font-size:15px;">Win / macOS / Linux</div><div class="kpi-sub">Detects CPU, RAM, GPU backend &amp; Python 3.10+</div></div>
        <div class="kpi-card"><div class="kpi-label">2. Drive &amp; Dependency Gate</div><div class="kpi-val" style="font-size:15px;">11 Live Checks</div><div class="kpi-sub">Flags missing PyYAML, NTFS read-only on macOS, FAT32 &amp; missing runtimes</div></div>
        <div class="kpi-card"><div class="kpi-label">3. Smart Agent &amp; Model Fit</div><div class="kpi-val" style="font-size:15px;">7 SOUL.md Agents</div><div class="kpi-sub">Scores every GGUF on your drive against host RAM</div></div>
        <div class="kpi-card"><div class="kpi-label">4. Full Error Debugger</div><div class="kpi-val" style="font-size:15px;">install-diagnostics.json</div><div class="kpi-sub">Captures exact command, exit code, stderr &amp; fix hint</div></div>`;
    }
    if ($("onbDepsCounts")) $("onbDepsCounts").textContent = "Connect drive & launch locally for live dependency inspection.";
    if ($("onbDepsList")) {
      $("onbDepsList").innerHTML = `
        <div class="onb-item"><div class="onb-item-body">
          <div class="onb-item-title">Terminal Quick Commands (Works on Windows, macOS &amp; Linux)</div>
          <pre class="ov-code" style="margin-top:8px;">python scripts/okv.py doctor --vault &lt;DRIVE_PATH&gt;
python scripts/okv.py onboard --vault &lt;DRIVE_PATH&gt; --install auto
python scripts/okv.py onboard --vault &lt;DRIVE_PATH&gt; --agent coordinator --launch</pre>
        </div></div>`;
    }
    if ($("onbAppsList")) {
      $("onbAppsList").innerHTML = `<div style="color:var(--text-muted);font-size:12px;">When run from your connected drive, OS-matched offline installers from <code>software/apps/</code> (Python, Git, 7-Zip, LibreOffice, Firefox ESR, VSCodium, OrcaSlicer, FreeCAD, KiCad, KeePassXC, VeraCrypt…) appear here as selectable checkboxes.</div>`;
    }
    if ($("onbModelSelect")) {
      $("onbModelSelect").innerHTML = `<option value="">(Connect drive locally to auto-score installed GGUF models)</option>`;
    }
    if ($("onbAgentsGrid")) {
      const sampleAgents = [
        ["coordinator", "OKV Master Coordinator", "All-rounder orchestrator & multi-agent router"],
        ["visual-analyst", "Visual Search & Image-Gen Analyst", "Offline image search (ZIM/local) & FLUX/Z-Image router"],
        ["home-automation", "Home Assistant & Local IoT Architect", "100% local smart home, HAOS, Zigbee & solar"],
        ["sysadmin-linux", "Linux Rescue & Offline Sysadmin", "Ubuntu 26.04, lightweight Linux ISOs, Ventoy & recovery"],
        ["field-ops", "Field Operations, Comms & GIS", "6,472 Field Manuals, medical/TCCC, maps & radio"],
        ["creative-media", "Creative Studio, CAD & 3D Printing", "Thingi10K STLs, BOSL2, OrcaSlicer, FreeCAD & KiCad"],
        ["security-crypto", "Offline Security & Crypto Hygiene", "KeePassXC, VeraCrypt, PGP, Syncthing & Tails"],
      ];
      $("onbAgentsGrid").innerHTML = sampleAgents.map(([id, name, role]) => `
        <div class="onb-agent-card ${id === "coordinator" ? "selected" : ""}">
          <div style="display:flex;justify-content:space-between;gap:6px;"><strong style="font-size:13px;">${esc(name)}</strong><span class="chip ok">SOUL.md</span></div>
          <div style="font-size:11.6px;color:var(--text-dim);">${esc(role)}</div>
        </div>`).join("");
    }
    if ($("onbAndroidSummary")) $("onbAndroidSummary").textContent = "Native Android 8.0–16+ APK + 13 bundled companion APKs + Termux CLI/MCP bridge";
    if ($("onbAndroidBody")) {
      $("onbAndroidBody").innerHTML = `
        <p style="margin:0 0 8px;">Plug your <strong>GPT + exFAT</strong> USB-C OKV drive into any Android phone or tablet and tap <code>OKV-ANDROID.apk</code> on the drive root:</p>
        <ul class="ov-bullets">
          <li><strong>Auto-detects USB-C drive</strong>, runs native Android <strong>SQLite3 FTS5</strong> search on <code>vault.db</code>, and shares the vault over your phone's <strong>Wi-Fi hotspot</strong>.</li>
          <li><strong>1-tap offline installs</strong> for bundled <strong>Kiwix</strong> (124+ ZIMs), <strong>PocketPal AI / Maid</strong> (phone GGUFs), <strong>Organic Maps</strong>, <strong>Termux</strong> (<code>okv-start-android-termux.sh</code>), <strong>Librera</strong>, <strong>KeePassDX</strong>, <strong>Briar</strong>, <strong>Meshtastic</strong>, <strong>Home Assistant FOSS</strong>, <strong>SDR++</strong> &amp; <strong>VLC</strong>.</li>
        </ul>`;
    }
  }

  async function refreshOnboardingView() {
    if (!$("view-onboarding")) return;
    if (!S.appMode) {
      renderOnboardingFallback();
      return;
    }
    if ($("onbFallbackNotice")) $("onbFallbackNotice").style.display = "none";
    try {
      const data = await apiGet("/api/onboarding/inspect");
      S.onbData = data;
      const insp = data.inspection || {};
      const rec = data.recommendation || {};
      const h = insp.host || {};
      const drv = insp.drive || {};
      const vs = insp.vault_summary || {};
      const c = insp.counts || {};

      // Pre-select default missing dependencies if nothing explicitly chosen yet
      if (S.onbSelectedDeps.size === 0) {
        (insp.dependencies || []).forEach((d) => {
          if (d.default_selected) S.onbSelectedDeps.add(d.id);
        });
      }

      if ($("onbVaultPathLine")) {
        $("onbVaultPathLine").textContent = drv.connected
          ? `Connected vault: ${drv.path} (${drv.filesystem || "local"} · ${drv.free_human || "?"} free / ${drv.total_human || "?"}) · Checked ${(insp.checked_at || "").replace("T", " ")}`
          : "No portable vault drive connected yet — plug in a drive or configure one in Drive Setup Wizard.";
      }

      if ($("tabBadgeOnboard")) {
        const attn = (c.error || 0) + (c.missing || 0);
        $("tabBadgeOnboard").textContent = attn > 0 ? `${attn} check` : "Ready";
        $("tabBadgeOnboard").className = c.error > 0 ? "badge err" : (attn > 0 ? "badge warn" : "badge ok");
        $("tabBadgeOnboard").style.display = "inline";
      }

      // Step 1: System & Drive KPI Cards
      if ($("onbSystemCards")) {
        $("onbSystemCards").innerHTML = `
          <div class="kpi-card">
            <div class="kpi-label">Host OS &amp; Python</div>
            <div class="kpi-val" style="font-size:17px;">${esc(h.os_label || "?")} (${esc(h.arch || "?")})</div>
            <div class="kpi-sub">Python ${esc(h.python_version || "?")} ${h.python_ok ? "✓ OK" : "✕ Upgrade 3.10+"}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">RAM, CPU &amp; AI Backend</div>
            <div class="kpi-val" style="font-size:17px;">${esc(h.ram_gb)} GB · ${esc(h.recommended_backend || "cpu")}</div>
            <div class="kpi-sub">${esc(h.cpu_threads)} threads · ${esc(h.gpu_name || "CPU")} · Tier: <strong>${esc(h.hardware_tier || "?")}</strong></div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Connected Vault Drive</div>
            <div class="kpi-val" style="font-size:17px;">${drv.connected ? esc(drv.filesystem || "Mounted") : "Not Connected"}</div>
            <div class="kpi-sub">${drv.connected ? `${esc(drv.free_human || "?")} free / ${esc(drv.total_human || "?")} · ${drv.writable ? "Read/Write" : "READ-ONLY"}` : "Select or plug in an OKV drive"}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Drive Assets Ready</div>
            <div class="kpi-val" style="font-size:17px;">${vs.zim_count || 0} ZIM · ${vs.gguf_count || 0} GGUF</div>
            <div class="kpi-sub">${vs.image_models_ready || 0} image models · ${vs.offline_apps_count || 0} offline app installers</div>
          </div>`;
      }

      // Error / Warning Banner
      const errs = insp.errors || [];
      const warns = insp.warnings || [];
      if ($("onbAlertBanner")) {
        if (errs.length || warns.length) {
          const allIssues = errs.map((e) => ({ ...e, sev: "ERROR" })).concat(warns.map((w) => ({ ...w, sev: "WARN" })));
          $("onbAlertBanner").className = errs.length ? "onb-err-banner" : "onb-err-banner warn";
          $("onbAlertBanner").style.display = "block";
          $("onbAlertBanner").innerHTML = `
            <div style="font-weight:700;margin-bottom:6px;">${errs.length ? `⚠ ${errs.length} Critical Error(s)` : `ℹ ${warns.length} Warning(s)`} Detected — Debug &amp; Fix Details:</div>
            ${allIssues.map((it) => `
              <div style="margin-bottom:5px;">
                <span class="chip ${it.sev === "ERROR" ? "err" : "warn"}">${it.sev}</span>
                <strong>${esc(it.name)}:</strong> ${esc(it.detail || "")}
                ${it.fix_hint ? `<div style="color:var(--accent);font-size:11.6px;margin-top:2px;">Fix: ${esc(it.fix_hint)}</div>` : ""}
              </div>`).join("")}`;
        } else {
          $("onbAlertBanner").style.display = "none";
        }
      }

      // Step 2: Dependencies & Bundled Offline Apps
      if ($("onbDepsCounts")) {
        $("onbDepsCounts").textContent = `${c.ok || 0} OK · ${c.warning || 0} warn · ${c.missing || 0} missing · ${c.error || 0} error (of ${c.total || 0})`;
      }
      renderOnboardingDeps();
      renderOnboardingApps();

      // Step 3: Models & 7 SOUL.md Agents
      const models = rec.models || [];
      if ($("onbModelSelect")) {
        if (models.length) {
          const prev = $("onbModelSelect").value;
          $("onbModelSelect").innerHTML = models.map((m, idx) => {
            const fitTag = m.fits_host ? `✓ Fits (~${m.est_ram_gb} GB RAM)` : `⚠ Tight/OOM (~${m.est_ram_gb} GB RAM)`;
            const recTag = idx === 0 ? " ★ Recommended" : "";
            return `<option value="${esc(m.path)}">${esc(m.filename)} (${esc(m.size_human)}) — ${fitTag}${recTag}</option>`;
          }).join("");
          if (prev && models.some((m) => m.path === prev)) {
            $("onbModelSelect").value = prev;
          } else if (rec.recommended_model) {
            $("onbModelSelect").value = rec.recommended_model.path;
          }
        } else {
          $("onbModelSelect").innerHTML = `<option value="">No local .gguf chat models found under ai/ (Grounded Search mode still works)</option>`;
        }
      }
      updateOnboardingModelReasons();
      renderOnboardingAgents();

      // Step 4: Show last diagnostics if available
      if (S.onbLastRun) {
        renderOnboardingDiagnostics(S.onbLastRun);
      } else if (data.last_diagnostics && (data.last_diagnostics.results || data.last_diagnostics.install)) {
        renderOnboardingDiagnostics(data.last_diagnostics);
      }

      // Step 5: Render Android USB-C Companion APK & bundled mobile apps card
      refreshOnboardingAndroidCard();
    } catch (ex) {
      if ($("onbDiagnosticsPanel")) {
        $("onbDiagnosticsPanel").innerHTML = `<div class="onb-diag-step err"><strong>Failed to inspect system/dependencies:</strong> ${esc(ex.message)}</div>`;
      }
    }
  }

  function renderOnboardingDeps() {
    if (!$("onbDepsList") || !S.onbData) return;
    const deps = (S.onbData.inspection && S.onbData.inspection.dependencies) || [];
    const pillCls = (st) => (st === "ok" ? "ok" : st === "error" ? "err" : "warn");
    $("onbDepsList").innerHTML = deps.map((d) => {
      const checked = S.onbSelectedDeps.has(d.id);
      const dis = !d.installable;
      return `
        <div class="onb-item status-${esc(d.status)}">
          <input type="checkbox" data-onb-dep="${esc(d.id)}" ${checked ? "checked" : ""} ${dis ? "disabled" : ""} style="margin-top:3px;" title="${dis ? "Diagnostic check only" : "Select to install/configure"}">
          <div class="onb-item-body">
            <div class="onb-item-top">
              <span class="onb-item-title">${esc(d.name)} ${d.required ? '<span class="chip" style="font-size:10px;">required</span>' : ""}</span>
              <span class="chip ${pillCls(d.status)}">${esc(d.status.toUpperCase())}</span>
            </div>
            <div class="onb-item-sub">${esc(d.summary)}${d.path ? ` <code style="font-size:10.5px;">${esc(d.path)}</code>` : ""}</div>
            ${d.error_detail ? `<div class="onb-inline-err">Error: ${esc(d.error_detail)}</div>` : ""}
            ${d.fix_hint && d.status !== "ok" ? `<div class="onb-inline-fix">Fix: ${esc(d.fix_hint)}</div>` : ""}
          </div>
        </div>`;
    }).join("");
    $("onbDepsList").querySelectorAll("[data-onb-dep]").forEach((cb) => {
      cb.onchange = () => {
        const id = cb.getAttribute("data-onb-dep");
        if (cb.checked) S.onbSelectedDeps.add(id);
        else S.onbSelectedDeps.delete(id);
      };
    });
  }

  function renderOnboardingApps() {
    if (!$("onbAppsList") || !S.onbData) return;
    const apps = (S.onbData.inspection && S.onbData.inspection.offline_apps) || [];
    const h = (S.onbData.inspection && S.onbData.inspection.host) || {};
    const q = (($("onbAppsFilter") && $("onbAppsFilter").value) || "").trim().toLowerCase();
    const filtered = q ? apps.filter((a) => `${a.name} ${a.filename} ${a.group} ${a.description}`.toLowerCase().includes(q)) : apps;
    if ($("onbAppsSummary")) {
      $("onbAppsSummary").textContent = `${apps.length} ${h.os_label || ""} offline installer(s) on drive · ${S.onbSelectedApps.size} selected`;
    }
    if (!filtered.length) {
      $("onbAppsList").innerHTML = `<div style="color:var(--text-muted);font-size:12px;">${apps.length ? "No bundled apps match your filter." : "No OS-matched offline installers found under software/apps/ on this drive."}</div>`;
      return;
    }
    $("onbAppsList").innerHTML = filtered.map((a) => {
      const checked = S.onbSelectedApps.has(a.id);
      return `
        <label class="onb-item" style="cursor:pointer;">
          <input type="checkbox" data-onb-app="${esc(a.id)}" ${checked ? "checked" : ""} style="margin-top:3px;">
          <div class="onb-item-body">
            <div class="onb-item-top">
              <span class="onb-item-title">${esc(a.name)}</span>
              <span class="chip">${esc(a.size_human)} · ${esc(a.group)}</span>
            </div>
            <div class="onb-item-sub">${esc(a.description)} <code style="font-size:10.3px;">${esc(a.filename)}</code></div>
          </div>
        </label>`;
    }).join("");
    $("onbAppsList").querySelectorAll("[data-onb-app]").forEach((cb) => {
      cb.onchange = () => {
        const id = cb.getAttribute("data-onb-app");
        if (cb.checked) S.onbSelectedApps.add(id);
        else S.onbSelectedApps.delete(id);
        if ($("onbAppsSummary")) {
          $("onbAppsSummary").textContent = `${apps.length} ${h.os_label || ""} offline installer(s) on drive · ${S.onbSelectedApps.size} selected`;
        }
      };
    });
  }

  function updateOnboardingModelReasons() {
    if (!$("onbModelReasons") || !S.onbData) return;
    const models = (S.onbData.recommendation && S.onbData.recommendation.models) || [];
    const cur = $("onbModelSelect") ? $("onbModelSelect").value : "";
    const m = models.find((x) => x.path === cur) || models[0];
    if (!m) {
      $("onbModelReasons").textContent = "No local chat GGUF selected — OKV will use Grounded Search fallback until a GGUF is added.";
      return;
    }
    $("onbModelReasons").innerHTML = `
      <span class="chip ${m.fits_host ? "ok" : "warn"}">${m.fits_host ? "Fits Host RAM" : "May Swap / OOM"}</span>
      <strong>${esc(m.profile_label || m.filename)}</strong> · ${esc((m.reasons || []).join(" · "))}`;
  }

  function renderOnboardingAgents() {
    if (!$("onbAgentsGrid") || !S.onbData) return;
    const agents = (S.onbData.recommendation && S.onbData.recommendation.agents) || [];
    $("onbAgentsGrid").innerHTML = agents.map((ag) => {
      const sel = ag.id === S.onbSelectedAgent;
      return `
        <div class="onb-agent-card ${sel ? "selected" : ""}" data-onb-agent="${esc(ag.id)}">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
            <strong style="font-size:13px;">${esc(ag.name)}</strong>
            <span class="chip ${ag.readiness === "ready" ? "ok" : "warn"}">${esc(ag.readiness)}</span>
          </div>
          <div style="font-size:11.6px;color:var(--text-dim);">${esc(ag.role)}</div>
          <div style="font-size:11px;color:var(--text-muted);">${(ag.default_skills || []).length} skills · ${ag.allowed_tools_count || 0} tools</div>
          <div style="font-size:11.2px;color:var(--accent);margin-top:2px;">${esc((ag.highlights || [])[0] || "")}</div>
        </div>`;
    }).join("");
    $("onbAgentsGrid").querySelectorAll("[data-onb-agent]").forEach((card) => {
      card.onclick = () => {
        S.onbSelectedAgent = card.getAttribute("data-onb-agent") || "coordinator";
        renderOnboardingAgents();
      };
    });
  }

  function _collectOnboardingSelection() {
    return [...S.onbSelectedDeps, ...S.onbSelectedApps];
  }

  function renderOnboardingDiagnostics(report) {
    if (!$("onbDiagnosticsPanel") || !report) return;
    const isLaunch = !!report.install;
    const installResults = isLaunch ? (report.install.results || []) : (report.results || []);
    const allErrors = report.errors || [];
    const ok = !!report.ok;
    const headerHtml = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
        <div>
          <span class="chip ${ok ? "ok" : "err"}">${ok ? "ALL CHECKS & STEPS SUCCEEDED" : `${allErrors.length} ERROR(S) — SEE DEBUG DETAILS BELOW`}</span>
          ${report.dry_run ? '<span class="chip warn">DRY RUN PREVIEW</span>' : ""}
          <small style="color:var(--text-muted);margin-left:6px;">${esc((report.timestamp || "").replace("T", " "))}</small>
        </div>
        ${report.diagnostics_path ? `<small style="color:var(--text-dim);">Saved: <code>${esc(report.diagnostics_path)}</code></small>` : ""}
      </div>`;

    let servicesHtml = "";
    if (isLaunch) {
      const ag = report.agent || {};
      const kw = report.kiwix || {};
      const ai = report.ai || {};
      servicesHtml = `
        <div class="onb-diag-step ${ag.error ? "err" : ""}">
          <strong>Starting Agent:</strong> ${esc(ag.name || ag.template || "coordinator")} <code>${esc(ag.agent_id || ag.template || "coordinator")}</code>
        </div>
        <div class="onb-diag-step ${kw.error ? "err" : ""}">
          <strong>Kiwix ZIM Server:</strong> ${kw.started ? `<span class="chip ok">RUNNING</span> <a href="${esc(kw.url || "#")}" target="_blank" rel="noopener">${esc(kw.url || "")}</a> (${kw.zim_count || 0} ZIMs)` : (kw.error ? `<span class="chip err">ERROR</span> ${esc(kw.error)}` : `<span class="chip">Skipped</span>`)}
        </div>
        <div class="onb-diag-step ${ai.error ? "err" : ""}">
          <strong>Local AI (llama-server):</strong> ${ai.started ? `<span class="chip ok">RUNNING</span> <code>${esc(ai.endpoint || "")}</code>` : (ai.error ? `<span class="chip err">ERROR</span> ${esc(ai.error)}` : `<span class="chip">Skipped</span>`)}
        </div>`;
    }

    const stepsHtml = installResults.map((r) => {
      const isErr = r.status === "error";
      const hasDetail = !!(r.command || r.stdout || r.stderr || r.exit_code);
      return `
        <div class="onb-diag-step ${isErr ? "err" : ""}">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <div><strong>${esc(r.name || r.id)}</strong> <code style="font-size:10.5px;">${esc(r.id)}</code></div>
            <span class="chip ${isErr ? "err" : (r.status === "installed" ? "ok" : "warn")}">${esc((r.status || "").toUpperCase())}${r.exit_code ? ` (exit ${r.exit_code})` : ""}</span>
          </div>
          <div style="margin-top:4px;color:var(--text-dim);">${esc(r.message || "")}</div>
          ${r.fix_hint ? `<div class="onb-inline-fix">Fix Hint: ${esc(r.fix_hint)}</div>` : ""}
          ${hasDetail ? `
            <details ${isErr ? "open" : ""} style="margin-top:6px;">
              <summary style="cursor:pointer;font-size:11.5px;color:var(--accent);">Debug Output (command / exit code / stdout / stderr)</summary>
              <pre>${esc([
                r.command ? `$ ${r.command}` : "",
                r.exit_code ? `exit_code: ${r.exit_code}` : "",
                r.stdout ? `--- stdout ---\n${r.stdout}` : "",
                r.stderr ? `--- stderr ---\n${r.stderr}` : "",
              ].filter(Boolean).join("\n"))}</pre>
            </details>` : ""}
        </div>`;
    }).join("");

    const extraErrs = allErrors.filter((e) => !installResults.some((r) => r.id === e.id && r.status === "error"));
    const extraErrHtml = extraErrs.map((e) => `
      <div class="onb-diag-step err">
        <div><span class="chip err">ERROR</span> <strong>${esc(e.name || e.id)}:</strong> ${esc(e.message || "")}</div>
        ${e.fix_hint ? `<div class="onb-inline-fix">Fix Hint: ${esc(e.fix_hint)}</div>` : ""}
        ${e.stderr ? `<details open style="margin-top:6px;"><summary style="cursor:pointer;font-size:11.5px;color:var(--accent);">Traceback / Error Detail</summary><pre>${esc(e.stderr)}</pre></details>` : ""}
      </div>`).join("");

    $("onbDiagnosticsPanel").innerHTML = headerHtml + servicesHtml + stepsHtml + extraErrHtml;
  }

  async function runOnboardingInstall(dryRun) {
    if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
    const ids = _collectOnboardingSelection();
    if (!ids.length) {
      toast("Select at least one dependency or offline app first.", "warn");
      return;
    }
    if ($("onbDiagnosticsPanel")) {
      $("onbDiagnosticsPanel").innerHTML = `<em>${dryRun ? "Running dry-run preview" : "Installing selected dependencies"} (${ids.length} item(s))…</em>`;
    }
    try {
      const res = await apiPost("/api/onboarding/install", {
        selected_ids: ids,
        dry_run: !!dryRun,
        allow_launch_gui_installers: !!($("chkOnbLaunchGui") && $("chkOnbLaunchGui").checked),
      });
      S.onbLastRun = res;
      renderOnboardingDiagnostics(res);
      toast(res.ok ? `${dryRun ? "Preview" : "Install"} finished cleanly!` : `Completed with ${res.error_count} error(s) — see Error Debugger below.`, res.ok ? "ok" : "err");
      if (!dryRun) await refreshOnboardingView();
    } catch (ex) {
      if ($("onbDiagnosticsPanel")) {
        $("onbDiagnosticsPanel").innerHTML = `<div class="onb-diag-step err"><strong>Request Error:</strong> ${esc(ex.message)}</div>`;
      }
      toast(ex.message, "err");
    }
  }

  async function runOnboardingLaunch() {
    if (!S.appMode) { toast("Requires local OKV desktop/server app.", "warn"); return; }
    const selDeps = _collectOnboardingSelection();
    const agentTemplate = S.onbSelectedAgent || "coordinator";
    const agentName = ($("onbAgentNameInput") && $("onbAgentNameInput").value || "").trim() || null;
    const modelPath = ($("onbModelSelect") && $("onbModelSelect").value) || null;
    const startKiwix = !!($("chkOnbStartKiwix") && $("chkOnbStartKiwix").checked);
    const startAi = !!($("chkOnbStartAi") && $("chkOnbStartAi").checked);

    if ($("onbDiagnosticsPanel")) {
      $("onbDiagnosticsPanel").innerHTML = `<em>Installing selected dependencies, provisioning <strong>${esc(agentTemplate)}</strong> agent &amp; starting offline services…</em>`;
    }
    try {
      const res = await apiPost("/api/onboarding/launch", {
        selected_deps: selDeps.length ? selDeps : ["agent_workspace", "hermes_config"],
        agent_template: agentTemplate,
        agent_name: agentName,
        model_path: modelPath,
        start_kiwix: startKiwix,
        start_ai: startAi,
      });
      S.onbLastRun = res;
      renderOnboardingDiagnostics(res);
      toast(res.ok ? `Agent "${res.agent && res.agent.name || agentTemplate}" launched cleanly!` : `Launch finished with ${res.error_count} error(s) — inspect Error Debugger below.`, res.ok ? "ok" : "err");
      await refreshOnboardingView();
    } catch (ex) {
      if ($("onbDiagnosticsPanel")) {
        $("onbDiagnosticsPanel").innerHTML = `<div class="onb-diag-step err"><strong>Launch Failed:</strong> ${esc(ex.message)}</div>`;
      }
      toast(ex.message, "err");
    }
  }

  async function refreshOnboardingAndroidCard() {
    if (!S.appMode || !$("onbAndroidBody")) return;
    try {
      const a = await apiGet("/api/android/status");
      if ($("onbAndroidSummary")) {
        $("onbAndroidSummary").textContent = `${a.okv_android_apk_present ? "OKV-ANDROID.apk READY (" + a.okv_android_apk_size + ")" : "OKV-ANDROID.apk pending"} · ${a.companion_ready_count}/${a.companion_total} Android companion APKs · ${(a.phone_friendly_ggufs || []).length} phone-sized GGUFs`;
      }
      const adbDevs = (a.adb && a.adb.devices) || [];
      const compHtml = (a.companions || []).map((c) => `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:5px 8px;border:1px solid var(--border);border-radius:7px;background:var(--bg-elev);">
          <div style="min-width:0;flex:1;">
            <strong style="font-size:12px;">${esc(c.name)}</strong>
            <div style="font-size:11px;color:var(--text-dim);">${esc(c.role)}</div>
          </div>
          <span class="chip ${c.bundled ? "ok" : ""}" style="flex-shrink:0;">${c.bundled ? esc(c.size_human || "READY") : "Not on drive"}</span>
        </div>`).join("");
      const adbBtn = adbDevs.length
        ? `<button id="btnOnbAdbInstall" class="btn btn-sm btn-success">Sideload OKV-ANDROID.apk via ADB (${adbDevs.length} phone connected)</button>`
        : `<small style="color:var(--text-muted);">No ADB phone attached — just plug this drive into Android via USB-C and tap <code>OKV-ANDROID.apk</code> directly.</small>`;
      $("onbAndroidBody").innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px;">
          <div>
            <span class="chip ${a.okv_android_apk_present ? "ok" : "warn"}">OKV-ANDROID.apk: ${a.okv_android_apk_present ? "READY" : "Not staged yet"}</span>
            <span class="chip ${a.termux_launcher_present ? "ok" : "warn"}">Termux Launcher: ${a.termux_launcher_present ? "READY" : "Missing"}</span>
            <span class="chip">${(a.phone_friendly_ggufs || []).length} Phone-Sized GGUFs</span>
          </div>
          <div>${adbBtn}</div>
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:7px;margin-bottom:8px;">${compHtml}</div>
        <div style="font-size:11.4px;color:var(--accent);">${esc(a.android_usb_note || "")}</div>`;
      if ($("btnOnbAdbInstall")) {
        $("btnOnbAdbInstall").onclick = async () => {
          try {
            const r = await apiPost("/api/android/adb-install", {});
            toast(r.ok ? "Installed OKV-ANDROID.apk via ADB!" : `ADB error: ${(r.errors && r.errors[0] && r.errors[0].message) || "failed"}`, r.ok ? "ok" : "err");
          } catch (ex) { toast(ex.message, "err"); }
        };
      }
    } catch (ex) {
      $("onbAndroidBody").innerHTML = `<span style="color:var(--danger);">${esc(ex.message)}</span>`;
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
