package io.offlineknowledgevault.app;

import android.app.ActivityManager;
import android.content.Context;
import android.os.Build;
import android.os.Environment;
import android.os.StatFs;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Comparator;
import java.util.Enumeration;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * Discovers connected USB-C / SD / internal Offline Knowledge Vault drives on Android,
 * inspects device RAM/CPU/ABI/permissions, inventories vault assets (ZIMs, GGUFs, APKs,
 * Field Manuals, 3D STLs, offline images), and scores local GGUF models for phone RAM.
 */
public class VaultDetector {

    private static final Set<String> NON_ZIM_DIRS = new HashSet<>(Arrays.asList(
            "runtime", "software", "ai", "app", "site", "data", "scripts", "status", ".git"
    ));

    public static class VaultScanResult {
        public File vaultDir;
        public List<String> candidatePaths = new ArrayList<>();
        public List<String> scanErrors = new ArrayList<>();
        public boolean hasAllFilesPermission;
        public boolean canRequestPackageInstalls;
        public long totalBytes;
        public long freeBytes;
        public List<File> zims = new ArrayList<>();
        public List<File> ggufs = new ArrayList<>();
        public List<File> apks = new ArrayList<>();
        public List<File> manuals = new ArrayList<>();
        public List<File> models3d = new ArrayList<>();
        public List<File> images = new ArrayList<>();
        public boolean hasVaultDb;
        public boolean hasIndexHtml;
        public boolean hasAgentWorkspace;
        public boolean hasTermuxLauncher;
    }

    public static boolean hasAllFilesAccess() {
        if (Build.VERSION.SDK_INT >= 30) {
            return Environment.isExternalStorageManager();
        }
        return true;
    }

    public static JSONObject inspectAndroidDevice(Context ctx) {
        JSONObject h = new JSONObject();
        try {
            ActivityManager am = (ActivityManager) ctx.getSystemService(Context.ACTIVITY_SERVICE);
            ActivityManager.MemoryInfo mi = new ActivityManager.MemoryInfo();
            double ramGb = 4.0;
            double availGb = 2.0;
            if (am != null) {
                am.getMemoryInfo(mi);
                ramGb = Math.round((mi.totalMem / (1024.0 * 1024.0 * 1024.0)) * 10.0) / 10.0;
                availGb = Math.round((mi.availMem / (1024.0 * 1024.0 * 1024.0)) * 10.0) / 10.0;
            }
            String abi = (Build.SUPPORTED_ABIS != null && Build.SUPPORTED_ABIS.length > 0)
                    ? Build.SUPPORTED_ABIS[0] : "arm64-v8a";
            int cores = Runtime.getRuntime().availableProcessors();
            String tier = ramGb >= 12.0 ? "flagship_phone"
                    : (ramGb >= 6.0 ? "mid_phone" : "compact_phone");
            String tierLabel = ramGb >= 12.0
                    ? "High-RAM Android (12+ GB — runs 4B–9B GGUFs + full ZIM & image search)"
                    : (ramGb >= 6.0
                    ? "Standard Android (6–12 GB — ideal for 0.8B–4B GGUF models)"
                    : "Compact Android (<6 GB — best with 270M–1.5B GGUF models)");

            h.put("platform", "android");
            h.put("os_key", "android");
            h.put("os_label", "Android " + Build.VERSION.RELEASE + " (API " + Build.VERSION.SDK_INT + ")");
            h.put("device_model", Build.MANUFACTURER + " " + Build.MODEL);
            h.put("arch", abi);
            h.put("ram_gb", ramGb);
            h.put("avail_ram_gb", availGb);
            h.put("cpu_threads", cores);
            h.put("hardware_tier", tier);
            h.put("hardware_tier_label", tierLabel);
            h.put("lan_ip", getLocalIpAddress());
            h.put("all_files_permission", hasAllFilesAccess());
            h.put("can_install_apks", Build.VERSION.SDK_INT < 26 || ctx.getPackageManager().canRequestPackageInstalls());
        } catch (Exception ignored) {
        }
        return h;
    }

    public static String getLocalIpAddress() {
        try {
            Enumeration<NetworkInterface> ifaces = NetworkInterface.getNetworkInterfaces();
            while (ifaces != null && ifaces.hasMoreElements()) {
                NetworkInterface ni = ifaces.nextElement();
                if (!ni.isUp() || ni.isLoopback()) continue;
                Enumeration<InetAddress> addrs = ni.getInetAddresses();
                while (addrs.hasMoreElements()) {
                    InetAddress addr = addrs.nextElement();
                    if (!addr.isLoopbackAddress() && addr instanceof Inet4Address) {
                        return addr.getHostAddress();
                    }
                }
            }
        } catch (Exception ignored) {
        }
        return "";
    }

    public static boolean looksLikeVault(File dir) {
        if (dir == null || !dir.exists() || !dir.isDirectory()) return false;
        return new File(dir, ".okv-manifest.json").exists()
                || new File(dir, ".okv-state.json").exists()
                || new File(dir, "vault.db").exists()
                || new File(dir, "catalog.yaml").exists()
                || new File(dir, "OKV-START-WINDOWS.cmd").exists()
                || new File(dir, "okv-start-linux.sh").exists();
    }

    public static VaultScanResult scanForVault(Context ctx, String preferredPath) {
        VaultScanResult res = new VaultScanResult();
        res.hasAllFilesPermission = hasAllFilesAccess();
        res.canRequestPackageInstalls = Build.VERSION.SDK_INT < 26
                || ctx.getPackageManager().canRequestPackageInstalls();

        List<File> probes = new ArrayList<>();
        if (preferredPath != null && !preferredPath.trim().isEmpty()) {
            File pref = new File(preferredPath.trim());
            probes.add(pref);
            probes.add(new File(pref, "OfflineKnowledgeVault"));
        }

        // Scan Android /storage/* (includes mounted USB-C OTG exFAT/FAT32 drives like /storage/1A2B-3C4D)
        File storageRoot = new File("/storage");
        File[] volumes = storageRoot.listFiles();
        if (volumes != null) {
            for (File vol : volumes) {
                String n = vol.getName();
                if ("self".equals(n) || "emulated".equals(n)) continue;
                probes.add(new File(vol, "OfflineKnowledgeVault"));
                probes.add(vol);
            }
        } else if (!res.hasAllFilesPermission) {
            res.scanErrors.add("Cannot list /storage volumes yet — tap 'Grant All Files Access' so Android lets OKV read your USB-C drive.");
        }

        // Fallback mount points & internal storage
        File ext = Environment.getExternalStorageDirectory();
        if (ext != null) {
            probes.add(new File(ext, "OfflineKnowledgeVault"));
            probes.add(new File(ext, "Download/OfflineKnowledgeVault"));
        }
        File mnt = new File("/mnt/media_rw");
        File[] mvols = mnt.listFiles();
        if (mvols != null) {
            for (File vol : mvols) {
                probes.add(new File(vol, "OfflineKnowledgeVault"));
                probes.add(vol);
            }
        }

        Set<String> seen = new HashSet<>();
        for (File cand : probes) {
            if (cand == null) continue;
            String p = cand.getAbsolutePath();
            if (seen.contains(p)) continue;
            seen.add(p);
            if (cand.exists() && cand.isDirectory()) {
                res.candidatePaths.add(p);
                if (res.vaultDir == null && looksLikeVault(cand)) {
                    res.vaultDir = cand;
                }
            }
        }

        if (res.vaultDir != null) {
            populateInventory(res);
        } else {
            if (!res.hasAllFilesPermission) {
                res.scanErrors.add("All Files Access permission is OFF. Grant it first, then tap 'Rescan USB-C Drive'.");
            } else {
                res.scanErrors.add("No OfflineKnowledgeVault drive detected under /storage/*. If your USB-C SSD is formatted NTFS, stock Android may not mount it natively (GPT + exFAT 128 KB clusters works natively on Android, Windows, macOS & Linux).");
            }
        }
        return res;
    }

    private static void populateInventory(VaultScanResult res) {
        File vp = res.vaultDir;
        res.hasVaultDb = new File(vp, "vault.db").exists();
        res.hasIndexHtml = new File(vp, "index.html").exists();
        res.hasAgentWorkspace = new File(vp, "ai/agents/SOUL.md").exists();
        res.hasTermuxLauncher = new File(vp, "okv-start-android-termux.sh").exists();

        try {
            StatFs sf = new StatFs(vp.getAbsolutePath());
            res.totalBytes = sf.getTotalBytes();
            res.freeBytes = sf.getAvailableBytes();
        } catch (Exception ex) {
            res.scanErrors.add("StatFs warning: " + ex.getMessage());
        }

        // Fast targeted scans (never crawl thousands of unpacked files blindly)
        File[] top = vp.listFiles();
        if (top != null) {
            for (File f : top) {
                String low = f.getName().toLowerCase(Locale.US);
                if (f.isFile()) {
                    if (low.endsWith(".zim")) res.zims.add(f);
                    else if (low.endsWith(".apk")) res.apks.add(f);
                    else if (low.endsWith(".gguf")) res.ggufs.add(f);
                } else if (f.isDirectory() && !NON_ZIM_DIRS.contains(low) && !low.startsWith(".")) {
                    collectByExt(f, res.zims, new String[]{".zim"}, 3, 400);
                }
            }
        }

        collectByExt(new File(vp, "ai"), res.ggufs, new String[]{".gguf"}, 3, 100);
        collectByExt(new File(vp, "software"), res.apks, new String[]{".apk"}, 3, 100);
        collectByExt(new File(vp, "runtime/android"), res.apks, new String[]{".apk"}, 2, 20);
        collectByExt(new File(vp, "survival"), res.manuals, new String[]{".pdf", ".epub", ".zim", ".zip"}, 3, 250);
        collectByExt(new File(vp, "books"), res.manuals, new String[]{".pdf", ".epub"}, 2, 150);
        collectByExt(new File(vp, "software/3d-models"), res.models3d, new String[]{".stl", ".3mf", ".obj", ".zip", ".tar.gz"}, 2, 200);
        collectByExt(new File(vp, "ai/generated-images"), res.images, new String[]{".png", ".jpg", ".jpeg", ".webp"}, 2, 200);
        collectByExt(new File(vp, "images"), res.images, new String[]{".png", ".jpg", ".jpeg", ".webp"}, 2, 200);

        Comparator<File> byName = (a, b) -> a.getName().compareToIgnoreCase(b.getName());
        Collections.sort(res.zims, byName);
        Collections.sort(res.apks, byName);
        Collections.sort(res.manuals, byName);
        Collections.sort(res.models3d, byName);
        Collections.sort(res.images, byName);
        Collections.sort(res.ggufs, (a, b) -> Long.compare(a.length(), b.length()));
    }

    private static void collectByExt(File dir, List<File> out, String[] exts, int maxDepth, int maxItems) {
        if (dir == null || !dir.exists() || !dir.isDirectory() || maxDepth < 0 || out.size() >= maxItems) return;
        File[] files = dir.listFiles();
        if (files == null) return;
        for (File f : files) {
            if (out.size() >= maxItems) return;
            if (f.isFile()) {
                String low = f.getName().toLowerCase(Locale.US);
                for (String e : exts) {
                    if (low.endsWith(e)) {
                        out.add(f);
                        break;
                    }
                }
            } else if (f.isDirectory() && maxDepth > 0 && !f.getName().startsWith(".")) {
                collectByExt(f, out, exts, maxDepth - 1, maxItems);
            }
        }
    }

    public static JSONArray scoreGgufsForAndroid(List<File> ggufs, double deviceRamGb) {
        JSONArray arr = new JSONArray();
        List<JSONObject> scored = new ArrayList<>();
        for (File f : ggufs) {
            String low = f.getName().toLowerCase(Locale.US);
            if (low.contains("mmproj") || low.contains("flux") || low.contains("z-image")
                    || low.contains("qwen-image") || low.contains("siglip") || low.contains("-vision-")) {
                continue;
            }
            double szGb = f.length() / (1024.0 * 1024.0 * 1024.0);
            double estRam = Math.max(0.8, szGb * 1.45 + 0.6);
            boolean fits = estRam <= deviceRamGb * 0.62;
            int score = fits ? 85 : 15;
            if (fits && szGb >= 0.8 && szGb <= deviceRamGb * 0.35) score += 20;
            if (low.contains("gemma-4") || low.contains("qwen3.5") || low.contains("gemma-3")) score += 8;
            try {
                JSONObject o = new JSONObject();
                o.put("filename", f.getName());
                o.put("path", f.getAbsolutePath());
                o.put("size_bytes", f.length());
                o.put("size_human", humanBytes(f.length()));
                o.put("est_ram_gb", Math.round(estRam * 10.0) / 10.0);
                o.put("fits_phone", fits);
                o.put("score", score);
                o.put("note", fits
                        ? String.format(Locale.US, "Runs well on %.1f GB Android (~%.1f GB RAM)", deviceRamGb, estRam)
                        : String.format(Locale.US, "Too large for %.1f GB phone (~%.1f GB needed; use on PC)", deviceRamGb, estRam));
                scored.add(o);
            } catch (Exception ignored) {
            }
        }
        Collections.sort(scored, (a, b) -> {
            boolean fa = a.optBoolean("fits_phone", false);
            boolean fb = b.optBoolean("fits_phone", false);
            if (fa != fb) return fb ? 1 : -1;
            int sc = Integer.compare(b.optInt("score", 0), a.optInt("score", 0));
            if (sc != 0) return sc;
            return Long.compare(a.optLong("size_bytes", 0), b.optLong("size_bytes", 0));
        });
        for (JSONObject o : scored) arr.put(o);
        return arr;
    }

    public static String humanBytes(long bytes) {
        if (bytes < 1000) return bytes + " B";
        double v = bytes;
        String[] units = {"B", "KB", "MB", "GB", "TB"};
        int idx = 0;
        while (v >= 1000.0 && idx < units.length - 1) {
            v /= 1000.0;
            idx++;
        }
        return String.format(Locale.US, idx >= 4 ? "%.2f %s" : "%.1f %s", v, units[idx]);
    }
}
