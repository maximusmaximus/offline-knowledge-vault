package io.offlineknowledgevault.app;

import android.content.Context;
import android.content.res.AssetManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Lightweight zero-dependency local HTTP server running inside the Android APK.
 * Serves the connected USB-C drive's Offline Knowledge Vault Web UI (or bundled
 * fallback UI) plus live SQLite3 FTS5 search, Android companion status & LAN sharing.
 */
public class VaultHttpServer {
    private final Context ctx;
    private volatile File vaultDir;
    private volatile VaultDetector.VaultScanResult scanResult;
    private volatile VaultDbBridge dbBridge;
    private ServerSocket serverSocket;
    private ExecutorService pool;
    private volatile boolean running = false;
    private volatile boolean lanEnabled = false;
    private volatile int port = 8765;
    private volatile String lastError = "";

    public VaultHttpServer(Context ctx) {
        this.ctx = ctx.getApplicationContext();
    }

    public synchronized void updateVault(VaultDetector.VaultScanResult scan) {
        this.scanResult = scan;
        File nextDir = (scan != null) ? scan.vaultDir : null;
        if (this.dbBridge != null) {
            this.dbBridge.close();
            this.dbBridge = null;
        }
        this.vaultDir = nextDir;
        VaultFileProvider.setVaultRoot(nextDir);
        if (nextDir != null) {
            this.dbBridge = new VaultDbBridge(nextDir);
        }
    }

    public synchronized boolean start(int preferredPort, boolean lan) {
        stop();
        this.lanEnabled = lan;
        InetAddress bindAddr = null;
        try {
            bindAddr = lan ? InetAddress.getByName("0.0.0.0") : InetAddress.getByName("127.0.0.1");
        } catch (Exception ignored) {
        }
        for (int p = preferredPort; p < preferredPort + 25; p++) {
            try {
                serverSocket = new ServerSocket(p, 32, bindAddr);
                this.port = p;
                this.running = true;
                this.lastError = "";
                break;
            } catch (IOException ex) {
                lastError = "Port bind warning on " + p + ": " + ex.getMessage();
            }
        }
        if (!running || serverSocket == null) {
            return false;
        }
        pool = Executors.newCachedThreadPool();
        Thread acceptThread = new Thread(() -> {
            while (running && serverSocket != null && !serverSocket.isClosed()) {
                try {
                    Socket client = serverSocket.accept();
                    pool.execute(() -> handleClient(client));
                } catch (IOException ex) {
                    if (running) lastError = ex.getMessage();
                }
            }
        }, "okv-android-httpd");
        acceptThread.setDaemon(true);
        acceptThread.start();
        return true;
    }

    public synchronized void stop() {
        running = false;
        if (serverSocket != null) {
            try {
                serverSocket.close();
            } catch (IOException ignored) {
            }
            serverSocket = null;
        }
        if (pool != null) {
            pool.shutdownNow();
            pool = null;
        }
    }

    public int getPort() {
        return port;
    }

    public boolean isRunning() {
        return running;
    }

    public boolean isLanEnabled() {
        return lanEnabled;
    }

    public String getLastError() {
        return lastError;
    }

    public String getLocalUrl() {
        return "http://127.0.0.1:" + port + "/";
    }

    public String getLanUrl() {
        String ip = VaultDetector.getLocalIpAddress();
        if (!lanEnabled || ip == null || ip.isEmpty()) return "";
        return "http://" + ip + ":" + port + "/";
    }

    private void handleClient(Socket sock) {
        try {
            sock.setSoTimeout(8000);
            InputStream rawIn = new BufferedInputStream(sock.getInputStream());
            OutputStream out = sock.getOutputStream();

            String reqLine = readLine(rawIn);
            if (reqLine == null || reqLine.isEmpty()) return;
            String[] parts = reqLine.split(" ");
            if (parts.length < 2) return;
            String rawTarget = parts[1];

            // Drain request headers
            String h;
            while ((h = readLine(rawIn)) != null && !h.isEmpty()) {
                // skip
            }

            String path = rawTarget;
            String query = "";
            int qIdx = rawTarget.indexOf('?');
            if (qIdx >= 0) {
                path = rawTarget.substring(0, qIdx);
                query = rawTarget.substring(qIdx + 1);
            }
            Map<String, String> qs = parseQuery(query);

            if ("/api/health".equals(path)) {
                JSONObject j = new JSONObject();
                j.put("ok", true);
                j.put("version", "2.0.0");
                j.put("platform", "android");
                j.put("app_mode", true);
                j.put("vault_connected", vaultDir != null && vaultDir.exists());
                sendJson(out, 200, j);
                return;
            }
            if ("/api/bootstrap".equals(path)) {
                sendJson(out, 200, buildBootstrapJson());
                return;
            }
            if ("/api/search".equals(path)) {
                String q = qs.getOrDefault("q", "");
                String cat = qs.getOrDefault("category", "");
                int lim = parseInt(qs.get("limit"), 200);
                if (dbBridge != null && dbBridge.exists()) {
                    sendJson(out, 200, dbBridge.search(q, cat, lim));
                } else {
                    JSONObject j = new JSONObject();
                    j.put("ok", true);
                    j.put("items", new JSONArray());
                    j.put("total", 0);
                    j.put("mode", "fallback");
                    sendJson(out, 200, j);
                }
                return;
            }
            if (path.startsWith("/api/entry/")) {
                String eid = URLDecoder.decode(path.substring("/api/entry/".length()), "UTF-8");
                if (dbBridge != null && dbBridge.exists()) {
                    sendJson(out, 200, dbBridge.getEntry(eid));
                } else {
                    sendJson(out, 404, new JSONObject().put("error", "vault.db not mounted"));
                }
                return;
            }
            if ("/api/android/status".equals(path) || "/api/onboarding/inspect".equals(path)) {
                sendJson(out, 200, buildAndroidStatusJson());
                return;
            }
            if ("/api/agents/status".equals(path)) {
                JSONObject ag = (dbBridge != null) ? dbBridge.readAgentRegistry(vaultDir) : new JSONObject().put("ok", false);
                sendJson(out, 200, ag);
                return;
            }
            if ("/api/android/files".equals(path)) {
                sendJson(out, 200, buildFilesJson(qs.getOrDefault("kind", "zim")));
                return;
            }
            if (path.startsWith("/api/images/file/")) {
                String rel = URLDecoder.decode(path.substring("/api/images/file/".length()), "UTF-8");
                serveVaultFile(out, rel);
                return;
            }

            // Static Web UI from connected USB-C vault drive, or fallback bundled inside APK assets/web/
            String rel = ("/".equals(path) || path.isEmpty()) ? "index.html" : path.substring(1);
            if ("vault-data.js".equals(rel)) {
                // Prefer drive's vault-data.js so static browser UI gets all 379 items seamlessly even if DB missing
                File vd = (vaultDir != null) ? new File(vaultDir, "vault-data.js") : null;
                if (vd != null && vd.isFile()) {
                    streamFile(out, vd, "application/javascript; charset=utf-8");
                    return;
                }
            }
            if (vaultDir != null) {
                File f = safeResolve(vaultDir, rel);
                if (f != null && f.isFile()) {
                    streamFile(out, f, guessMime(f.getName()));
                    return;
                }
                File fSite = safeResolve(new File(vaultDir, "site"), rel);
                if (fSite != null && fSite.isFile()) {
                    streamFile(out, fSite, guessMime(fSite.getName()));
                    return;
                }
            }
            if (serveAsset(out, "web/" + rel)) {
                return;
            }
            sendText(out, 404, "text/plain", "Not found: " + rel);
        } catch (Exception ignored) {
        } finally {
            try {
                sock.close();
            } catch (IOException ignored) {
            }
        }
    }

    private JSONObject buildBootstrapJson() throws Exception {
        JSONObject j = new JSONObject();
        j.put("app_mode", dbBridge != null && dbBridge.exists());
        j.put("version", "2.0.0");
        j.put("platform", "android");
        j.put("db_installed", dbBridge != null && dbBridge.exists());
        j.put("vault_dir", vaultDir != null ? vaultDir.getAbsolutePath() : JSONObject.NULL);
        j.put("lan_ip", lanEnabled ? VaultDetector.getLocalIpAddress() : JSONObject.NULL);
        if (dbBridge != null && dbBridge.exists()) {
            j.put("db_meta", dbBridge.getMeta());
        }
        return j;
    }

    private JSONObject buildAndroidStatusJson() throws Exception {
        JSONObject dev = VaultDetector.inspectAndroidDevice(ctx);
        VaultDetector.VaultScanResult sc = this.scanResult;
        List<CompanionApps.AppSpec> apps = CompanionApps.discover(ctx, sc != null ? sc.apks : null);

        JSONObject j = new JSONObject();
        j.put("ok", true);
        j.put("device", dev);
        j.put("server_url", getLocalUrl());
        j.put("lan_url", getLanUrl());
        j.put("vault_connected", sc != null && sc.vaultDir != null);
        j.put("vault_dir", sc != null && sc.vaultDir != null ? sc.vaultDir.getAbsolutePath() : "");
        if (sc != null) {
            j.put("has_vault_db", sc.hasVaultDb);
            j.put("has_index_html", sc.hasIndexHtml);
            j.put("has_agent_workspace", sc.hasAgentWorkspace);
            j.put("has_termux_launcher", sc.hasTermuxLauncher);
            j.put("free_human", VaultDetector.humanBytes(sc.freeBytes));
            j.put("total_human", VaultDetector.humanBytes(sc.totalBytes));
            j.put("zim_count", sc.zims.size());
            j.put("gguf_count", sc.ggufs.size());
            j.put("apk_count", sc.apks.size());
            j.put("manual_count", sc.manuals.size());
            j.put("models3d_count", sc.models3d.size());
            j.put("image_count", sc.images.size());
            j.put("recommended_models", VaultDetector.scoreGgufsForAndroid(sc.ggufs, dev.optDouble("ram_gb", 6.0)));
            JSONArray errs = new JSONArray();
            for (String e : sc.scanErrors) errs.put(e);
            if (dbBridge != null && !dbBridge.getLastError().isEmpty()) errs.put(dbBridge.getLastError());
            j.put("errors", errs);
        }
        j.put("companion_apps", CompanionApps.toJson(apps));
        return j;
    }

    private JSONObject buildFilesJson(String kind) throws Exception {
        JSONObject j = new JSONObject();
        JSONArray arr = new JSONArray();
        VaultDetector.VaultScanResult sc = this.scanResult;
        if (sc != null) {
            List<File> src;
            switch (kind) {
                case "gguf": src = sc.ggufs; break;
                case "manual": src = sc.manuals; break;
                case "3d": src = sc.models3d; break;
                case "image": src = sc.images; break;
                case "apk": src = sc.apks; break;
                default: src = sc.zims; break;
            }
            for (File f : src) {
                JSONObject o = new JSONObject();
                o.put("name", f.getName());
                o.put("path", f.getAbsolutePath());
                o.put("size_bytes", f.length());
                o.put("size_human", VaultDetector.humanBytes(f.length()));
                arr.put(o);
            }
        }
        j.put("kind", kind);
        j.put("count", arr.length());
        j.put("files", arr);
        return j;
    }

    private void serveVaultFile(OutputStream out, String rel) throws IOException {
        if (vaultDir == null) {
            sendText(out, 404, "text/plain", "Vault not connected");
            return;
        }
        File f = safeResolve(vaultDir, rel);
        if (f == null || !f.isFile()) {
            sendText(out, 404, "text/plain", "File not found");
            return;
        }
        streamFile(out, f, guessMime(f.getName()));
    }

    private boolean serveAsset(OutputStream out, String assetPath) {
        AssetManager am = ctx.getAssets();
        try (InputStream in = am.open(assetPath)) {
            ByteArrayOutputStream baos = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) baos.write(buf, 0, n);
            sendBytes(out, 200, guessMime(assetPath), baos.toByteArray());
            return true;
        } catch (IOException ex) {
            return false;
        }
    }

    private File safeResolve(File base, String rel) {
        if (base == null || rel == null) return null;
        try {
            File target = new File(base, rel);
            String bc = base.getCanonicalPath();
            String tc = target.getCanonicalPath();
            if (tc.equals(bc) || tc.startsWith(bc + File.separator)) {
                return target;
            }
        } catch (IOException ignored) {
        }
        return null;
    }

    private void streamFile(OutputStream out, File f, String mime) throws IOException {
        long len = f.length();
        String hdr = "HTTP/1.1 200 OK\r\n"
                + "Content-Type: " + mime + "\r\n"
                + "Content-Length: " + len + "\r\n"
                + "Cache-Control: no-store\r\n"
                + "Connection: close\r\n\r\n";
        out.write(hdr.getBytes(StandardCharsets.US_ASCII));
        byte[] buf = new byte[32768];
        try (FileInputStream in = new FileInputStream(f)) {
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
            }
        }
        out.flush();
    }

    private void sendJson(OutputStream out, int code, JSONObject obj) throws IOException {
        sendBytes(out, code, "application/json; charset=utf-8", obj.toString().getBytes(StandardCharsets.UTF_8));
    }

    private void sendText(OutputStream out, int code, String mime, String text) throws IOException {
        sendBytes(out, code, mime + "; charset=utf-8", text.getBytes(StandardCharsets.UTF_8));
    }

    private void sendBytes(OutputStream out, int code, String mime, byte[] data) throws IOException {
        String reason = (code == 200) ? "OK" : (code == 404 ? "Not Found" : "Error");
        String hdr = "HTTP/1.1 " + code + " " + reason + "\r\n"
                + "Content-Type: " + mime + "\r\n"
                + "Content-Length: " + data.length + "\r\n"
                + "Cache-Control: no-store\r\n"
                + "Connection: close\r\n\r\n";
        out.write(hdr.getBytes(StandardCharsets.US_ASCII));
        out.write(data);
        out.flush();
    }

    private static String readLine(InputStream in) throws IOException {
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        int b;
        while ((b = in.read()) != -1) {
            if (b == '\n') break;
            if (b != '\r') baos.write(b);
            if (baos.size() > 8192) break;
        }
        if (b == -1 && baos.size() == 0) return null;
        return baos.toString("UTF-8");
    }

    private static Map<String, String> parseQuery(String q) {
        Map<String, String> m = new HashMap<>();
        if (q == null || q.isEmpty()) return m;
        for (String pair : q.split("&")) {
            int eq = pair.indexOf('=');
            try {
                if (eq > 0) {
                    m.put(URLDecoder.decode(pair.substring(0, eq), "UTF-8"),
                            URLDecoder.decode(pair.substring(eq + 1), "UTF-8"));
                } else if (!pair.isEmpty()) {
                    m.put(URLDecoder.decode(pair, "UTF-8"), "");
                }
            } catch (Exception ignored) {
            }
        }
        return m;
    }

    private static int parseInt(String s, int def) {
        try {
            return (s != null && !s.isEmpty()) ? Integer.parseInt(s) : def;
        } catch (Exception ex) {
            return def;
        }
    }

    private static String guessMime(String name) {
        String low = name.toLowerCase(Locale.US);
        if (low.endsWith(".html") || low.endsWith(".htm")) return "text/html; charset=utf-8";
        if (low.endsWith(".css")) return "text/css; charset=utf-8";
        if (low.endsWith(".js")) return "application/javascript; charset=utf-8";
        if (low.endsWith(".json")) return "application/json; charset=utf-8";
        if (low.endsWith(".svg")) return "image/svg+xml";
        if (low.endsWith(".png")) return "image/png";
        if (low.endsWith(".jpg") || low.endsWith(".jpeg")) return "image/jpeg";
        if (low.endsWith(".webp")) return "image/webp";
        if (low.endsWith(".pdf")) return "application/pdf";
        return "application/octet-stream";
    }
}
