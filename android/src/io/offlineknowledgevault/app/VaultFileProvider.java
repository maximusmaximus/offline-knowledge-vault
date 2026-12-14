package io.offlineknowledgevault.app;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;

/**
 * Zero-dependency read-only ContentProvider that safely exposes files from the
 * connected USB-C Offline Knowledge Vault drive to Android's Package Installer
 * (for bundled APKs) and external viewers (Kiwix, Librera, Organic Maps, VLC).
 */
public class VaultFileProvider extends ContentProvider {
    public static final String AUTHORITY = "io.offlineknowledgevault.app.fileprovider";
    private static volatile File sVaultRoot = null;

    public static void setVaultRoot(File root) {
        sVaultRoot = root;
    }

    public static Uri uriForFile(File file) {
        if (sVaultRoot == null || file == null) {
            return null;
        }
        try {
            String rootCanon = sVaultRoot.getCanonicalPath();
            String fileCanon = file.getCanonicalPath();
            if (!fileCanon.startsWith(rootCanon)) {
                return null;
            }
            String rel = fileCanon.substring(rootCanon.length());
            while (rel.startsWith("/")) {
                rel = rel.substring(1);
            }
            return new Uri.Builder()
                    .scheme("content")
                    .authority(AUTHORITY)
                    .appendEncodedPath(Uri.encode(rel, "/"))
                    .build();
        } catch (IOException ex) {
            return null;
        }
    }

    private File resolveFile(Uri uri) throws FileNotFoundException {
        File root = sVaultRoot;
        if (root == null) {
            throw new FileNotFoundException("No active OKV vault root set.");
        }
        String rel = uri.getPath();
        if (rel == null) {
            throw new FileNotFoundException("Empty URI path.");
        }
        while (rel.startsWith("/")) {
            rel = rel.substring(1);
        }
        File target = new File(root, rel);
        try {
            String rootCanon = root.getCanonicalPath();
            String targetCanon = target.getCanonicalPath();
            if (!targetCanon.equals(rootCanon) && !targetCanon.startsWith(rootCanon + File.separator)) {
                throw new SecurityException("Path escapes connected vault root: " + rel);
            }
            if (!target.exists() || !target.isFile()) {
                throw new FileNotFoundException("File not found in vault: " + rel);
            }
            return target;
        } catch (IOException ex) {
            throw new FileNotFoundException("IO error resolving vault path: " + ex.getMessage());
        }
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] selectionArgs, String sortOrder) {
        try {
            File f = resolveFile(uri);
            String[] cols = (projection != null && projection.length > 0)
                    ? projection
                    : new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
            MatrixCursor cursor = new MatrixCursor(cols, 1);
            Object[] row = new Object[cols.length];
            for (int i = 0; i < cols.length; i++) {
                if (OpenableColumns.DISPLAY_NAME.equals(cols[i])) {
                    row[i] = f.getName();
                } else if (OpenableColumns.SIZE.equals(cols[i])) {
                    row[i] = f.length();
                } else {
                    row[i] = null;
                }
            }
            cursor.addRow(row);
            return cursor;
        } catch (FileNotFoundException ex) {
            return new MatrixCursor(new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE}, 0);
        }
    }

    @Override
    public String getType(Uri uri) {
        String p = uri.getPath();
        if (p == null) return "application/octet-stream";
        String low = p.toLowerCase();
        if (low.endsWith(".apk")) return "application/vnd.android.package-archive";
        if (low.endsWith(".zim")) return "application/octet-stream";
        if (low.endsWith(".pdf")) return "application/pdf";
        if (low.endsWith(".epub")) return "application/epub+zip";
        if (low.endsWith(".png")) return "image/png";
        if (low.endsWith(".jpg") || low.endsWith(".jpeg")) return "image/jpeg";
        if (low.endsWith(".webp")) return "image/webp";
        if (low.endsWith(".svg")) return "image/svg+xml";
        if (low.endsWith(".md") || low.endsWith(".txt") || low.endsWith(".json") || low.endsWith(".yaml")) return "text/plain";
        if (low.endsWith(".html") || low.endsWith(".htm")) return "text/html";
        if (low.endsWith(".mp4") || low.endsWith(".mkv")) return "video/*";
        if (low.endsWith(".mp3") || low.endsWith(".ogg") || low.endsWith(".flac")) return "audio/*";
        if (low.endsWith(".zip")) return "application/zip";
        return "application/octet-stream";
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        File f = resolveFile(uri);
        return ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        throw new UnsupportedOperationException("Read-only vault provider");
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("Read-only vault provider");
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("Read-only vault provider");
    }
}
