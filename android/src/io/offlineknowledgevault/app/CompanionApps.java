package io.offlineknowledgevault.app;

import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Discovers bundled offline Android APKs on the connected USB-C drive, checks which ones
 * are already installed on the Android device, and provides 1-tap Install or Open intents.
 */
public class CompanionApps {

    public static class AppSpec {
        public final String id;
        public final String name;
        public final String packageName;
        public final String role;
        public final String[] apkHints;
        public boolean installed;
        public File bundledApk;

        public AppSpec(String id, String name, String packageName, String role, String... apkHints) {
            this.id = id;
            this.name = name;
            this.packageName = packageName;
            this.role = role;
            this.apkHints = apkHints;
        }
    }

    public static List<AppSpec> discover(Context ctx, List<File> driveApks) {
        List<AppSpec> specs = new ArrayList<>();
        specs.add(new AppSpec("kiwix", "Kiwix Offline Reader", "org.kiwix.kiwixmobile",
                "Reads all 124+ offline .zim encyclopedias (Wikipedia, WikiMed, iFixit, Field Manuals).",
                "kiwix"));
        specs.add(new AppSpec("pocketpal", "PocketPal AI (Local GGUF)", "com.pocketpalai",
                "Runs offline GGUF LLMs (Gemma 3/4, Qwen 3.5) right off your USB-C drive.",
                "pocketpal", "app-prod-release"));
        specs.add(new AppSpec("maid", "Maid AI (llama.cpp / NPU)", "com.danemadsen.maid",
                "Lightweight open-source llama.cpp Android chat runner with Hexagon NPU option.",
                "maid-android"));
        specs.add(new AppSpec("organicmaps", "Organic Maps (Offline GPS)", "app.organicmaps",
                "Turn-by-turn offline navigation with zero telemetry using .mwm maps.",
                "organicmaps"));
        specs.add(new AppSpec("termux", "Termux (Full OKV CLI & MCP)", "com.termux",
                "Runs full Python OKV CLI, okv doctor, MCP server & Hermes Agent via okv-start-android-termux.sh.",
                "termux"));
        specs.add(new AppSpec("librera", "Librera Pro (PDF / EPUB)", "com.foobnix.pro.pdf.reader",
                "Offline reader for 6,472 Field Manuals, survival PDFs & Project Gutenberg EPUBs.",
                "librera"));
        specs.add(new AppSpec("keepassdx", "KeePassDX Password Vault", "com.kunzisoft.keepass.libre",
                "Zero-cloud KeePass encrypted password database.",
                "keepassdx"));
        specs.add(new AppSpec("briar", "Briar Off-Grid Messenger", "org.briarproject.briar.android",
                "Peer-to-peer encrypted messaging over Bluetooth, Wi-Fi & Tor without cell towers.",
                "briar"));
        specs.add(new AppSpec("meshtastic", "Meshtastic LoRa Mesh", "com.geeksville.mesh",
                "Off-grid long-range LoRa radio text & GPS mesh networking.",
                "meshtastic", "androidapp-fdroid"));
        specs.add(new AppSpec("homeassistant", "Home Assistant FOSS", "io.homeassistant.companion.android.minimal",
                "Zero-Google-Play local smart-home & solar/energy dashboard.",
                "app-minimal-release", "home-assistant"));
        specs.add(new AppSpec("sdrpp", "SDR++ Radio Receiver", "org.sdrpp.sdrpp",
                "USB-OTG software-defined radio receiver for weather, NOAA & amateur bands.",
                "sdrpp"));
        specs.add(new AppSpec("vlc", "VLC Offline Media Player", "org.videolan.vlc",
                "Plays offline training videos, Khan Academy & LibriVox audiobooks.",
                "vlc-android"));
        specs.add(new AppSpec("fdroid", "F-Droid FOSS App Store", "org.fdroid.fdroid",
                "Offline-friendly open-source Android app catalog.",
                "f-droid"));

        PackageManager pm = ctx.getPackageManager();
        for (AppSpec sp : specs) {
            sp.installed = isInstalled(pm, sp.packageName);
            if (!sp.installed && "librera".equals(sp.id)) {
                sp.installed = isInstalled(pm, "com.foobnix.pdf.reader");
            }
            if (driveApks != null) {
                for (File apk : driveApks) {
                    String low = apk.getName().toLowerCase(Locale.US);
                    if (low.contains("okv-android")) continue;
                    for (String hint : sp.apkHints) {
                        if (low.contains(hint)) {
                            sp.bundledApk = apk;
                            break;
                        }
                    }
                    if (sp.bundledApk != null) break;
                }
            }
        }
        return specs;
    }

    private static boolean isInstalled(PackageManager pm, String pkg) {
        try {
            pm.getPackageInfo(pkg, 0);
            return true;
        } catch (Exception ex) {
            return false;
        }
    }

    public static JSONArray toJson(List<AppSpec> specs) {
        JSONArray arr = new JSONArray();
        for (AppSpec sp : specs) {
            try {
                JSONObject o = new JSONObject();
                o.put("id", sp.id);
                o.put("name", sp.name);
                o.put("package", sp.packageName);
                o.put("role", sp.role);
                o.put("installed", sp.installed);
                o.put("bundled", sp.bundledApk != null);
                if (sp.bundledApk != null) {
                    o.put("apk_file", sp.bundledApk.getName());
                    o.put("apk_path", sp.bundledApk.getAbsolutePath());
                    o.put("size_human", VaultDetector.humanBytes(sp.bundledApk.length()));
                }
                arr.put(o);
            } catch (Exception ignored) {
            }
        }
        return arr;
    }

    public static String installApk(Context ctx, File apkFile) {
        try {
            Uri uri = VaultFileProvider.uriForFile(apkFile);
            if (uri == null) {
                return "Could not build FileProvider URI for " + apkFile.getAbsolutePath();
            }
            Intent intent = new Intent(Intent.ACTION_VIEW);
            intent.setDataAndType(uri, "application/vnd.android.package-archive");
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(intent);
            return null;
        } catch (Exception ex) {
            return "APK install intent failed: " + ex.getMessage();
        }
    }

    public static String openInstalledApp(Context ctx, String packageName) {
        try {
            Intent launch = ctx.getPackageManager().getLaunchIntentForPackage(packageName);
            if (launch == null && "com.foobnix.pro.pdf.reader".equals(packageName)) {
                launch = ctx.getPackageManager().getLaunchIntentForPackage("com.foobnix.pdf.reader");
            }
            if (launch == null) {
                return "App is not installed yet: " + packageName;
            }
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(launch);
            return null;
        } catch (Exception ex) {
            return "Could not launch " + packageName + ": " + ex.getMessage();
        }
    }

    public static String openVaultFile(Context ctx, File file) {
        try {
            Uri uri = VaultFileProvider.uriForFile(file);
            if (uri == null) {
                return "Unable to expose file via VaultFileProvider: " + file.getName();
            }
            String low = file.getName().toLowerCase(Locale.US);
            Intent intent = new Intent(Intent.ACTION_VIEW);
            String mime = "application/octet-stream";
            if (low.endsWith(".pdf")) mime = "application/pdf";
            else if (low.endsWith(".epub")) mime = "application/epub+zip";
            else if (low.endsWith(".png")) mime = "image/png";
            else if (low.endsWith(".jpg") || low.endsWith(".jpeg")) mime = "image/jpeg";
            else if (low.endsWith(".webp")) mime = "image/webp";
            else if (low.endsWith(".md") || low.endsWith(".txt")) mime = "text/plain";
            else if (low.endsWith(".apk")) mime = "application/vnd.android.package-archive";
            else if (low.endsWith(".zim")) {
                // Prefer Kiwix directly if installed
                if (isInstalled(ctx.getPackageManager(), "org.kiwix.kiwixmobile")) {
                    intent.setPackage("org.kiwix.kiwixmobile");
                }
            }
            intent.setDataAndType(uri, mime);
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(intent);
            return null;
        } catch (Exception ex) {
            return "No viewer app found for " + file.getName() + " (" + ex.getMessage() + "). Install Kiwix, Librera, or PocketPal from the Apps tab.";
        }
    }
}
