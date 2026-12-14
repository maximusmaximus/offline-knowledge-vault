package io.offlineknowledgevault.app;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Offline Knowledge Vault — Native Android Companion APK.
 * Automatically detects connected USB-C / SD vault drives, runs native SQLite3 FTS5
 * search + embedded local/LAN HTTP server, opens ZIMs/PDFs/images/3D models, scores
 * local GGUF AI models for phone RAM, installs bundled companion APKs in 1 tap, and
 * surfaces clear installation/permission diagnostics.
 */
public class MainActivity extends Activity {

    private static final String PREFS = "okv_android_prefs";
    private static final String KEY_CUSTOM_PATH = "custom_vault_path";
    private static final String KEY_LAN_SHARE = "lan_share";

    private static final int COL_BG = Color.parseColor("#090F1E");
    private static final int COL_CARD = Color.parseColor("#111B33");
    private static final int COL_ELEV = Color.parseColor("#182544");
    private static final int COL_BORDER = Color.parseColor("#25365E");
    private static final int COL_ACCENT = Color.parseColor("#38BDF8");
    private static final int COL_OK = Color.parseColor("#22C55E");
    private static final int COL_WARN = Color.parseColor("#F59E0B");
    private static final int COL_ERR = Color.parseColor("#EF4444");
    private static final int COL_TEXT = Color.parseColor("#F1F5F9");
    private static final int COL_DIM = Color.parseColor("#94A3B8");

    private VaultHttpServer httpServer;
    private VaultDetector.VaultScanResult lastScan;
    private JSONObject lastDevice;
    private List<CompanionApps.AppSpec> lastApps = new ArrayList<>();
    private final List<String> runtimeErrors = new ArrayList<>();

    private TextView headerStatus;
    private FrameLayout tabHost;
    private LinearLayout setupContainer;
    private LinearLayout filesListContainer;
    private LinearLayout appsListContainer;
    private TextView debugText;
    private WebView webView;
    private View[] tabPages = new View[5];
    private Button[] navButtons = new Button[5];

    private int activeTab = 0;
    private String activeFileKind = "zim";
    private String fileSearchQuery = "";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        httpServer = new VaultHttpServer(this);
        buildUi();
        rescanAndRefresh(true);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        // Triggered when a USB-C storage drive is plugged in
        toast("USB storage attached — rescanning for Offline Knowledge Vault...");
        rescanAndRefresh(false);
    }

    @Override
    protected void onResume() {
        super.onResume();
        // Refresh automatically after user returns from Android Storage/Install Settings
        rescanAndRefresh(false);
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        if (httpServer != null) {
            httpServer.stop();
        }
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private GradientDrawable roundedBox(int fill, int stroke, int radiusDp) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(fill);
        d.setCornerRadius(dp(radiusDp));
        if (stroke != 0) d.setStroke(dp(1), stroke);
        return d;
    }

    private void buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(COL_BG);

        // Top Bar
        LinearLayout topBar = new LinearLayout(this);
        topBar.setOrientation(LinearLayout.HORIZONTAL);
        topBar.setBackgroundColor(COL_CARD);
        topBar.setPadding(dp(14), dp(12), dp(14), dp(10));
        topBar.setGravity(Gravity.CENTER_VERTICAL);

        LinearLayout titleCol = new LinearLayout(this);
        titleCol.setOrientation(LinearLayout.VERTICAL);
        titleCol.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        TextView brand = new TextView(this);
        brand.setText("Offline Knowledge Vault");
        brand.setTextColor(COL_TEXT);
        brand.setTextSize(17f);
        brand.setTypeface(null, Typeface.BOLD);
        titleCol.addView(brand);

        headerStatus = new TextView(this);
        headerStatus.setText("Scanning USB-C & local storage...");
        headerStatus.setTextColor(COL_ACCENT);
        headerStatus.setTextSize(12f);
        titleCol.addView(headerStatus);
        topBar.addView(titleCol);

        Button btnRescan = makeButton("Rescan", COL_ELEV, COL_ACCENT);
        btnRescan.setOnClickListener(v -> {
            toast("Rescanning connected drives...");
            rescanAndRefresh(true);
        });
        topBar.addView(btnRescan);
        root.addView(topBar);

        // Center Tab Host
        tabHost = new FrameLayout(this);
        tabHost.setLayoutParams(new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        tabPages[0] = buildSetupPage();
        tabPages[1] = buildWebPage();
        tabPages[2] = buildFilesPage();
        tabPages[3] = buildAppsPage();
        tabPages[4] = buildDebugPage();
        for (View p : tabPages) {
            tabHost.addView(p);
        }
        root.addView(tabHost);

        // Bottom 5-Tab Navigation Bar
        LinearLayout navBar = new LinearLayout(this);
        navBar.setOrientation(LinearLayout.HORIZONTAL);
        navBar.setBackgroundColor(COL_CARD);
        navBar.setPadding(dp(6), dp(6), dp(6), dp(8));

        String[] labels = {"Setup", "Vault UI", "Files", "Apps & AI", "Debug"};
        for (int i = 0; i < labels.length; i++) {
            final int idx = i;
            Button b = new Button(this);
            b.setAllCaps(false);
            b.setText(labels[i]);
            b.setTextSize(12f);
            b.setPadding(dp(4), dp(8), dp(4), dp(8));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
            lp.setMargins(dp(3), 0, dp(3), 0);
            b.setLayoutParams(lp);
            b.setOnClickListener(v -> selectTab(idx));
            navButtons[i] = b;
            navBar.addView(b);
        }
        root.addView(navBar);

        setContentView(root);
        selectTab(0);
    }

    private View buildSetupPage() {
        ScrollView sv = new ScrollView(this);
        sv.setFillViewport(true);
        setupContainer = new LinearLayout(this);
        setupContainer.setOrientation(LinearLayout.VERTICAL);
        setupContainer.setPadding(dp(12), dp(12), dp(12), dp(20));
        sv.addView(setupContainer);
        return sv;
    }

    private View buildWebPage() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setBackgroundColor(COL_ELEV);
        bar.setPadding(dp(8), dp(6), dp(8), dp(6));

        Button bBack = makeButton("Back", COL_CARD, COL_TEXT);
        bBack.setOnClickListener(v -> {
            if (webView != null && webView.canGoBack()) webView.goBack();
        });
        Button bReload = makeButton("Reload UI", COL_CARD, COL_ACCENT);
        bReload.setOnClickListener(v -> loadWebUi());
        Button bBrowser = makeButton("Open in Browser", COL_CARD, COL_OK);
        bBrowser.setOnClickListener(v -> {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(httpServer.getLocalUrl())));
            } catch (Exception ex) {
                logError("Browser open failed: " + ex.getMessage());
            }
        });
        bar.addView(bBack);
        bar.addView(spacer(dp(6)));
        bar.addView(bReload);
        bar.addView(spacer(dp(6)));
        bar.addView(bBrowser);
        box.addView(bar);

        webView = new WebView(this);
        webView.setLayoutParams(new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        webView.setBackgroundColor(COL_BG);
        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setAllowFileAccess(true);
        ws.setBuiltInZoomControls(true);
        ws.setDisplayZoomControls(false);
        webView.setWebViewClient(new WebViewClient());
        webView.setWebChromeClient(new WebChromeClient());
        box.addView(webView);
        return box;
    }

    private View buildFilesPage() {
        LinearLayout outer = new LinearLayout(this);
        outer.setOrientation(LinearLayout.VERTICAL);
        outer.setPadding(dp(12), dp(10), dp(12), dp(10));

        LinearLayout chips = new LinearLayout(this);
        chips.setOrientation(LinearLayout.HORIZONTAL);
        String[][] kinds = {{"zim", "ZIMs"}, {"gguf", "AI GGUF"}, {"manual", "Manuals"}, {"3d", "3D STL"}, {"image", "Images"}};
        for (String[] k : kinds) {
            Button cb = makeButton(k[1], COL_ELEV, COL_ACCENT);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
            lp.setMargins(dp(2), 0, dp(2), dp(8));
            cb.setLayoutParams(lp);
            cb.setTextSize(11f);
            cb.setOnClickListener(v -> {
                activeFileKind = k[0];
                renderFilesList();
            });
            chips.addView(cb);
        }
        outer.addView(chips);

        EditText search = new EditText(this);
        search.setHint("Filter files on connected USB-C drive...");
        search.setHintTextColor(COL_DIM);
        search.setTextColor(COL_TEXT);
        search.setBackground(roundedBox(COL_CARD, COL_BORDER, 8));
        search.setPadding(dp(12), dp(10), dp(12), dp(10));
        search.setTextSize(13f);
        search.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {
                fileSearchQuery = s.toString().trim().toLowerCase(Locale.US);
                renderFilesList();
            }
            @Override public void afterTextChanged(Editable s) {}
        });
        outer.addView(search);

        ScrollView sv = new ScrollView(this);
        sv.setLayoutParams(new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        filesListContainer = new LinearLayout(this);
        filesListContainer.setOrientation(LinearLayout.VERTICAL);
        filesListContainer.setPadding(0, dp(8), 0, dp(16));
        sv.addView(filesListContainer);
        outer.addView(sv);
        return outer;
    }

    private View buildAppsPage() {
        ScrollView sv = new ScrollView(this);
        sv.setFillViewport(true);
        appsListContainer = new LinearLayout(this);
        appsListContainer.setOrientation(LinearLayout.VERTICAL);
        appsListContainer.setPadding(dp(12), dp(12), dp(12), dp(20));
        sv.addView(appsListContainer);
        return sv;
    }

    private View buildDebugPage() {
        LinearLayout outer = new LinearLayout(this);
        outer.setOrientation(LinearLayout.VERTICAL);
        outer.setPadding(dp(12), dp(12), dp(12), dp(12));

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        Button btnCopy = makeButton("Copy Full Debug JSON", COL_ACCENT, Color.parseColor("#041322"));
        btnCopy.setOnClickListener(v -> copyText("OKV Android Diagnostics", buildDebugReport()));
        Button btnRefresh = makeButton("Refresh Diagnostics", COL_ELEV, COL_TEXT);
        btnRefresh.setOnClickListener(v -> rescanAndRefresh(false));
        row.addView(btnCopy);
        row.addView(spacer(dp(8)));
        row.addView(btnRefresh);
        outer.addView(row);

        ScrollView sv = new ScrollView(this);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f);
        lp.topMargin = dp(10);
        sv.setLayoutParams(lp);
        debugText = new TextView(this);
        debugText.setTypeface(Typeface.MONOSPACE);
        debugText.setTextColor(COL_TEXT);
        debugText.setTextSize(11.5f);
        debugText.setBackground(roundedBox(COL_CARD, COL_BORDER, 10));
        debugText.setPadding(dp(12), dp(12), dp(12), dp(12));
        sv.addView(debugText);
        outer.addView(sv);
        return outer;
    }

    private void selectTab(int idx) {
        activeTab = idx;
        for (int i = 0; i < tabPages.length; i++) {
            tabPages[i].setVisibility(i == idx ? View.VISIBLE : View.GONE);
            boolean sel = (i == idx);
            navButtons[i].setBackground(roundedBox(sel ? COL_ACCENT : COL_ELEV, sel ? COL_ACCENT : COL_BORDER, 8));
            navButtons[i].setTextColor(sel ? Color.parseColor("#041322") : COL_TEXT);
        }
        if (idx == 1 && webView != null && (webView.getUrl() == null || webView.getUrl().isEmpty())) {
            loadWebUi();
        }
    }

    private void rescanAndRefresh(boolean reloadWeb) {
        SharedPreferences sp = getSharedPreferences(PREFS, MODE_PRIVATE);
        String customPath = sp.getString(KEY_CUSTOM_PATH, "");
        boolean lan = sp.getBoolean(KEY_LAN_SHARE, false);

        lastDevice = VaultDetector.inspectAndroidDevice(this);
        lastScan = VaultDetector.scanForVault(this, customPath);
        lastApps = CompanionApps.discover(this, lastScan.apks);
        httpServer.updateVault(lastScan);
        if (!httpServer.isRunning() || httpServer.isLanEnabled() != lan) {
            boolean started = httpServer.start(8765, lan);
            if (!started) {
                logError("Local HTTP server failed to bind: " + httpServer.getLastError());
            }
        }

        if (lastScan.vaultDir != null) {
            headerStatus.setText("Connected: " + lastScan.vaultDir.getAbsolutePath()
                    + " (" + lastScan.zims.size() + " ZIM, " + lastScan.ggufs.size() + " GGUF)");
            headerStatus.setTextColor(COL_OK);
        } else {
            headerStatus.setText(lastScan.hasAllFilesPermission
                    ? "No USB-C vault detected — plug in exFAT drive or set path"
                    : "Tap 'Grant All Files Access' to read USB-C drive");
            headerStatus.setTextColor(COL_WARN);
        }

        renderSetupPage();
        renderFilesList();
        renderAppsList();
        if (debugText != null) debugText.setText(buildDebugReport());
        if (reloadWeb) loadWebUi();
    }

    private void loadWebUi() {
        if (webView != null && httpServer != null && httpServer.isRunning()) {
            webView.loadUrl(httpServer.getLocalUrl());
        }
    }

    private void renderSetupPage() {
        setupContainer.removeAllViews();
        VaultDetector.VaultScanResult sc = lastScan;
        JSONObject dev = lastDevice;

        // 1. Hardware & Permissions Card
        LinearLayout hwCard = makeCard("1. Android Device & Permissions Check");
        addInfoLine(hwCard, "Device: " + dev.optString("device_model") + " · " + dev.optString("os_label"));
        addInfoLine(hwCard, "CPU / RAM: " + dev.optString("arch") + " (" + dev.optInt("cpu_threads") + " cores) · "
                + dev.optDouble("ram_gb") + " GB RAM (" + dev.optDouble("avail_ram_gb") + " GB free)");
        addInfoLine(hwCard, "Tier: " + dev.optString("hardware_tier_label"));
        addBadgeLine(hwCard, "All Files Access (USB-C / SD)", sc.hasAllFilesPermission,
                sc.hasAllFilesPermission ? "GRANTED" : "REQUIRED FOR USB-C");
        addBadgeLine(hwCard, "Install Bundled Companion APKs", sc.canRequestPackageInstalls,
                sc.canRequestPackageInstalls ? "ENABLED" : "TAP TO ALLOW");

        LinearLayout permRow = new LinearLayout(this);
        permRow.setOrientation(LinearLayout.HORIZONTAL);
        permRow.setPadding(0, dp(8), 0, 0);
        if (!sc.hasAllFilesPermission && Build.VERSION.SDK_INT >= 30) {
            Button bPerm = makeButton("Grant All Files Access", COL_WARN, Color.parseColor("#041322"));
            bPerm.setOnClickListener(v -> openAllFilesSettings());
            permRow.addView(bPerm);
            permRow.addView(spacer(dp(8)));
        }
        if (!sc.canRequestPackageInstalls && Build.VERSION.SDK_INT >= 26) {
            Button bApk = makeButton("Allow APK Installs", COL_ELEV, COL_ACCENT);
            bApk.setOnClickListener(v -> openInstallPackagesSettings());
            permRow.addView(bApk);
        }
        if (permRow.getChildCount() > 0) hwCard.addView(permRow);
        setupContainer.addView(hwCard);

        // 2. Connected Drive & LAN Hotspot Sharing Card
        LinearLayout drvCard = makeCard("2. Connected USB-C Drive & Local Server");
        if (sc.vaultDir != null) {
            addInfoLine(drvCard, "Vault Path: " + sc.vaultDir.getAbsolutePath());
            addInfoLine(drvCard, "Storage: " + VaultDetector.humanBytes(sc.freeBytes) + " free / "
                    + VaultDetector.humanBytes(sc.totalBytes));
            addInfoLine(drvCard, "Ready Assets: " + sc.zims.size() + " ZIMs · " + sc.ggufs.size()
                    + " GGUFs · " + sc.apks.size() + " APKs · " + sc.manuals.size()
                    + " Manuals · " + sc.models3d.size() + " 3D · " + sc.images.size() + " Images");
            addBadgeLine(drvCard, "SQLite FTS5 Database (vault.db)", sc.hasVaultDb, sc.hasVaultDb ? "READY" : "CATALOG FALLBACK");
            addBadgeLine(drvCard, "7 SOUL.md Personas & 18 SKILL.md Packs", sc.hasAgentWorkspace, sc.hasAgentWorkspace ? "READY" : "NOT STAGED");
        } else {
            addInfoLine(drvCard, "No OfflineKnowledgeVault folder found yet. Plug in your exFAT USB-C SSD/flash drive or enter its mount path below.");
        }
        addInfoLine(drvCard, "Local Server: " + httpServer.getLocalUrl()
                + (httpServer.isLanEnabled() && !httpServer.getLanUrl().isEmpty() ? "\nHotspot LAN URL: " + httpServer.getLanUrl() : ""));

        LinearLayout pathRow = new LinearLayout(this);
        pathRow.setOrientation(LinearLayout.HORIZONTAL);
        pathRow.setPadding(0, dp(8), 0, 0);
        EditText pathInput = new EditText(this);
        pathInput.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        pathInput.setHint("/storage/XXXX-XXXX/OfflineKnowledgeVault");
        pathInput.setHintTextColor(COL_DIM);
        pathInput.setTextColor(COL_TEXT);
        pathInput.setTextSize(12f);
        pathInput.setBackground(roundedBox(COL_BG, COL_BORDER, 6));
        pathInput.setPadding(dp(8), dp(8), dp(8), dp(8));
        pathInput.setText(getSharedPreferences(PREFS, MODE_PRIVATE).getString(KEY_CUSTOM_PATH, ""));
        Button bSavePath = makeButton("Set Path", COL_ACCENT, Color.parseColor("#041322"));
        bSavePath.setOnClickListener(v -> {
            getSharedPreferences(PREFS, MODE_PRIVATE).edit()
                    .putString(KEY_CUSTOM_PATH, pathInput.getText().toString().trim()).apply();
            rescanAndRefresh(true);
        });
        pathRow.addView(pathInput);
        pathRow.addView(spacer(dp(6)));
        pathRow.addView(bSavePath);
        drvCard.addView(pathRow);

        LinearLayout actRow = new LinearLayout(this);
        actRow.setOrientation(LinearLayout.HORIZONTAL);
        actRow.setPadding(0, dp(8), 0, 0);
        Button bOpenUi = makeButton("Open Search & Vault UI", COL_OK, Color.parseColor("#041322"));
        bOpenUi.setOnClickListener(v -> selectTab(1));
        boolean lanNow = getSharedPreferences(PREFS, MODE_PRIVATE).getBoolean(KEY_LAN_SHARE, false);
        Button bLan = makeButton(lanNow ? "LAN Hotspot: ON" : "Share on Wi-Fi Hotspot",
                lanNow ? COL_ACCENT : COL_ELEV, lanNow ? Color.parseColor("#041322") : COL_TEXT);
        bLan.setOnClickListener(v -> {
            getSharedPreferences(PREFS, MODE_PRIVATE).edit().putBoolean(KEY_LAN_SHARE, !lanNow).apply();
            rescanAndRefresh(false);
        });
        actRow.addView(bOpenUi);
        actRow.addView(spacer(dp(8)));
        actRow.addView(bLan);
        drvCard.addView(actRow);
        setupContainer.addView(drvCard);

        // 3. Recommended Phone Local AI Model Card
        LinearLayout aiCard = makeCard("3. Best Local AI Model for This Android Device");
        JSONArray models = VaultDetector.scoreGgufsForAndroid(sc.ggufs, dev.optDouble("ram_gb", 6.0));
        if (models.length() > 0) {
            JSONObject best = models.optJSONObject(0);
            if (best != null) {
                addInfoLine(aiCard, "Recommended: " + best.optString("filename")
                        + " (" + best.optString("size_human") + ")");
                addInfoLine(aiCard, best.optString("note"));
                addInfoLine(aiCard, "Install PocketPal AI or Maid from the 'Apps & AI' tab, then select this GGUF right from your USB-C drive.");
            }
        } else {
            addInfoLine(aiCard, "No .gguf models detected yet on the connected drive.");
        }
        setupContainer.addView(aiCard);

        // 4. Errors & Troubleshooting Card (always shown if any warnings/errors exist)
        if (!sc.scanErrors.isEmpty() || !runtimeErrors.isEmpty()) {
            LinearLayout errCard = makeCard("Warnings & Error Diagnostics");
            errCard.setBackground(roundedBox(Color.parseColor("#2A1215"), COL_ERR, 10));
            for (String e : sc.scanErrors) addInfoLine(errCard, "• " + e);
            for (String e : runtimeErrors) addInfoLine(errCard, "• " + e);
            setupContainer.addView(errCard);
        }
    }

    private void renderFilesList() {
        if (filesListContainer == null) return;
        filesListContainer.removeAllViews();
        VaultDetector.VaultScanResult sc = lastScan;
        if (sc == null || sc.vaultDir == null) {
            addEmptyNote(filesListContainer, "Connect your USB-C vault drive in the Setup tab to browse offline ZIMs, GGUFs, Field Manuals, 3D STLs & images.");
            return;
        }
        List<File> src;
        switch (activeFileKind) {
            case "gguf": src = sc.ggufs; break;
            case "manual": src = sc.manuals; break;
            case "3d": src = sc.models3d; break;
            case "image": src = sc.images; break;
            default: src = sc.zims; break;
        }
        int shown = 0;
        for (File f : src) {
            if (!fileSearchQuery.isEmpty() && !f.getName().toLowerCase(Locale.US).contains(fileSearchQuery)) {
                continue;
            }
            shown++;
            LinearLayout row = new LinearLayout(this);
            row.setOrientation(LinearLayout.HORIZONTAL);
            row.setBackground(roundedBox(COL_CARD, COL_BORDER, 8));
            row.setPadding(dp(10), dp(10), dp(10), dp(10));
            row.setGravity(Gravity.CENTER_VERTICAL);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            lp.bottomMargin = dp(6);
            row.setLayoutParams(lp);

            LinearLayout col = new LinearLayout(this);
            col.setOrientation(LinearLayout.VERTICAL);
            col.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
            TextView tvName = new TextView(this);
            tvName.setText(f.getName());
            tvName.setTextColor(COL_TEXT);
            tvName.setTextSize(13f);
            tvName.setTypeface(null, Typeface.BOLD);
            col.addView(tvName);

            TextView tvSub = new TextView(this);
            tvSub.setText(VaultDetector.humanBytes(f.length()) + " · " + f.getParentFile().getName());
            tvSub.setTextColor(COL_DIM);
            tvSub.setTextSize(11.5f);
            col.addView(tvSub);
            row.addView(col);

            boolean isGguf = "gguf".equals(activeFileKind);
            Button btn = makeButton(isGguf ? "Copy Path" : "Open", COL_ELEV, COL_ACCENT);
            btn.setOnClickListener(v -> {
                if (isGguf) {
                    copyText("GGUF Path", f.getAbsolutePath());
                } else {
                    String err = CompanionApps.openVaultFile(this, f);
                    if (err != null) {
                        logError(err);
                        toast(err);
                    }
                }
            });
            row.addView(btn);
            filesListContainer.addView(row);
        }
        if (shown == 0) {
            addEmptyNote(filesListContainer, "No matching " + activeFileKind.toUpperCase(Locale.US) + " files found on this drive.");
        }
    }

    private void renderAppsList() {
        if (appsListContainer == null) return;
        appsListContainer.removeAllViews();

        // Termux Full OKV CLI & MCP Card
        LinearLayout termCard = makeCard("Run Full OKV Python Server, CLI & MCP in Termux");
        String vp = (lastScan != null && lastScan.vaultDir != null) ? lastScan.vaultDir.getAbsolutePath() : "/storage/<USB-ID>/OfflineKnowledgeVault";
        String cmd = "bash \"" + vp + "/okv-start-android-termux.sh\"";
        addInfoLine(termCard, "Install Termux below, run `termux-setup-storage` once, then run:\n" + cmd);
        Button bCopyTerm = makeButton("Copy Termux Launch Command", COL_ACCENT, Color.parseColor("#041322"));
        bCopyTerm.setOnClickListener(v -> copyText("Termux Command", cmd));
        termCard.addView(bCopyTerm);
        appsListContainer.addView(termCard);

        // Bundled Companion APKs
        for (CompanionApps.AppSpec app : lastApps) {
            LinearLayout card = new LinearLayout(this);
            card.setOrientation(LinearLayout.VERTICAL);
            card.setBackground(roundedBox(COL_CARD, app.installed ? COL_OK : COL_BORDER, 9));
            card.setPadding(dp(12), dp(10), dp(12), dp(10));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            lp.bottomMargin = dp(8);
            card.setLayoutParams(lp);

            TextView t = new TextView(this);
            String stateTag = app.installed ? "  [INSTALLED]" : (app.bundledApk != null ? "  [ON DRIVE]" : "  [NOT ON DRIVE]");
            t.setText(app.name + stateTag);
            t.setTextColor(app.installed ? COL_OK : (app.bundledApk != null ? COL_ACCENT : COL_DIM));
            t.setTextSize(14f);
            t.setTypeface(null, Typeface.BOLD);
            card.addView(t);

            addInfoLine(card, app.role);
            if (app.bundledApk != null) {
                addInfoLine(card, "APK: " + app.bundledApk.getName() + " (" + VaultDetector.humanBytes(app.bundledApk.length()) + ")");
            }

            LinearLayout btns = new LinearLayout(this);
            btns.setOrientation(LinearLayout.HORIZONTAL);
            btns.setPadding(0, dp(6), 0, 0);
            if (app.installed) {
                Button bOpen = makeButton("Open App", COL_OK, Color.parseColor("#041322"));
                bOpen.setOnClickListener(v -> {
                    String err = CompanionApps.openInstalledApp(this, app.packageName);
                    if (err != null) { logError(err); toast(err); }
                });
                btns.addView(bOpen);
                btns.addView(spacer(dp(8)));
            }
            if (app.bundledApk != null) {
                Button bInst = makeButton(app.installed ? "Reinstall / Update APK" : "Install APK from Drive",
                        COL_ACCENT, Color.parseColor("#041322"));
                bInst.setOnClickListener(v -> {
                    String err = CompanionApps.installApk(this, app.bundledApk);
                    if (err != null) { logError(err); toast(err); }
                });
                btns.addView(bInst);
            }
            if (btns.getChildCount() > 0) card.addView(btns);
            appsListContainer.addView(card);
        }
    }

    private String buildDebugReport() {
        try {
            JSONObject rep = new JSONObject();
            rep.put("app", "Offline Knowledge Vault Android Companion v2.0.0");
            rep.put("device", lastDevice != null ? lastDevice : new JSONObject());
            rep.put("server_running", httpServer != null && httpServer.isRunning());
            rep.put("server_url", httpServer != null ? httpServer.getLocalUrl() : "");
            rep.put("lan_url", httpServer != null ? httpServer.getLanUrl() : "");
            if (lastScan != null) {
                rep.put("vault_dir", lastScan.vaultDir != null ? lastScan.vaultDir.getAbsolutePath() : "");
                rep.put("candidate_paths", new JSONArray(lastScan.candidatePaths));
                rep.put("scan_errors", new JSONArray(lastScan.scanErrors));
                rep.put("counts", new JSONObject()
                        .put("zims", lastScan.zims.size())
                        .put("ggufs", lastScan.ggufs.size())
                        .put("apks", lastScan.apks.size())
                        .put("manuals", lastScan.manuals.size())
                        .put("models3d", lastScan.models3d.size())
                        .put("images", lastScan.images.size()));
            }
            rep.put("runtime_errors", new JSONArray(runtimeErrors));
            rep.put("companion_apps", CompanionApps.toJson(lastApps));
            return rep.toString(2);
        } catch (Exception ex) {
            return "Debug report error: " + ex.getMessage();
        }
    }

    private void openAllFilesSettings() {
        if (Build.VERSION.SDK_INT >= 30) {
            try {
                Intent i = new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                        Uri.parse("package:" + getPackageName()));
                startActivity(i);
                return;
            } catch (Exception ex) {
                try {
                    startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
                    return;
                } catch (Exception ex2) {
                    logError("Could not open storage settings: " + ex2.getMessage());
                }
            }
        }
    }

    private void openInstallPackagesSettings() {
        if (Build.VERSION.SDK_INT >= 26) {
            try {
                Intent i = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + getPackageName()));
                startActivity(i);
            } catch (Exception ex) {
                logError("Could not open unknown app sources settings: " + ex.getMessage());
            }
        }
    }

    private LinearLayout makeCard(String title) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(roundedBox(COL_CARD, COL_BORDER, 10));
        card.setPadding(dp(12), dp(12), dp(12), dp(12));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(10);
        card.setLayoutParams(lp);
        TextView h = new TextView(this);
        h.setText(title);
        h.setTextColor(COL_ACCENT);
        h.setTextSize(14.5f);
        h.setTypeface(null, Typeface.BOLD);
        h.setPadding(0, 0, 0, dp(6));
        card.addView(h);
        return card;
    }

    private void addInfoLine(LinearLayout parent, String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(COL_TEXT);
        tv.setTextSize(12.5f);
        tv.setPadding(0, dp(2), 0, dp(2));
        parent.addView(tv);
    }

    private void addBadgeLine(LinearLayout parent, String label, boolean ok, String badge) {
        TextView tv = new TextView(this);
        tv.setText((ok ? "✓ " : "⚠ ") + label + " — " + badge);
        tv.setTextColor(ok ? COL_OK : COL_WARN);
        tv.setTextSize(12.5f);
        tv.setTypeface(null, Typeface.BOLD);
        tv.setPadding(0, dp(2), 0, dp(2));
        parent.addView(tv);
    }

    private void addEmptyNote(LinearLayout parent, String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(COL_DIM);
        tv.setTextSize(13f);
        tv.setPadding(dp(8), dp(16), dp(8), dp(16));
        parent.addView(tv);
    }

    private Button makeButton(String label, int bg, int fg) {
        Button b = new Button(this);
        b.setAllCaps(false);
        b.setText(label);
        b.setTextColor(fg);
        b.setTextSize(12f);
        b.setBackground(roundedBox(bg, COL_BORDER, 7));
        b.setPadding(dp(10), dp(6), dp(10), dp(6));
        b.setMinimumHeight(dp(36));
        return b;
    }

    private View spacer(int widthPx) {
        View v = new View(this);
        v.setLayoutParams(new LinearLayout.LayoutParams(widthPx, 1));
        return v;
    }

    private void copyText(String label, String value) {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm != null) {
            cm.setPrimaryClip(ClipData.newPlainText(label, value));
            toast("Copied " + label + " to clipboard!");
        }
    }

    private void logError(String msg) {
        runtimeErrors.add(msg);
        if (debugText != null) debugText.setText(buildDebugReport());
    }

    private void toast(String msg) {
        Toast.makeText(this, msg, Toast.LENGTH_LONG).show();
    }
}
