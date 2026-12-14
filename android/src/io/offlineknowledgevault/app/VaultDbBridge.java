package io.offlineknowledgevault.app;

import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Native Android SQLite3 bridge for `<vault>/vault.db`.
 * Uses SQLite FTS5 (`entries_fts`) when available on the device ROM and falls back
 * transparently to SQL LIKE search if an older Android OEM omits FTS5.
 */
public class VaultDbBridge {
    private final File dbFile;
    private SQLiteDatabase db;
    private String lastError = "";

    public VaultDbBridge(File vaultDir) {
        this.dbFile = (vaultDir != null) ? new File(vaultDir, "vault.db") : null;
    }

    public boolean exists() {
        return dbFile != null && dbFile.exists() && dbFile.length() > 4096;
    }

    public String getLastError() {
        return lastError;
    }

    private synchronized SQLiteDatabase open() {
        if (db != null && db.isOpen()) return db;
        if (!exists()) return null;
        try {
            db = SQLiteDatabase.openDatabase(
                    dbFile.getAbsolutePath(),
                    null,
                    SQLiteDatabase.OPEN_READONLY | SQLiteDatabase.NO_LOCALIZED_COLLATORS
            );
            lastError = "";
            return db;
        } catch (Exception ex) {
            lastError = "SQLite open failed: " + ex.getMessage();
            return null;
        }
    }

    public synchronized void close() {
        if (db != null) {
            try {
                db.close();
            } catch (Exception ignored) {
            }
            db = null;
        }
    }

    public JSONObject getMeta() {
        JSONObject out = new JSONObject();
        SQLiteDatabase conn = open();
        if (conn == null) return out;
        Cursor c = null;
        try {
            c = conn.rawQuery("SELECT key, value FROM meta", null);
            while (c.moveToNext()) {
                String k = c.getString(0);
                String v = c.getString(1);
                out.put(k, v);
            }
            out.put("db_size_bytes", dbFile.length());
            out.put("db_path", dbFile.getAbsolutePath());
        } catch (Exception ex) {
            lastError = "meta query error: " + ex.getMessage();
        } finally {
            if (c != null) c.close();
        }
        return out;
    }

    public JSONObject search(String query, String category, int limit) {
        JSONObject res = new JSONObject();
        JSONArray items = new JSONArray();
        SQLiteDatabase conn = open();
        if (conn == null) {
            try {
                res.put("items", items);
                res.put("total", 0);
                res.put("mode", "no_db");
                res.put("error", lastError);
            } catch (Exception ignored) {
            }
            return res;
        }

        int cap = Math.max(1, Math.min(limit <= 0 ? 150 : limit, 500));
        String q = (query == null) ? "" : query.trim();
        String cat = (category == null) ? "" : category.trim();
        String mode = "sqlite_like";

        Cursor c = null;
        try {
            if (!q.isEmpty()) {
                String fts = buildFtsQuery(q);
                if (!fts.isEmpty()) {
                    try {
                        StringBuilder sql = new StringBuilder();
                        List<String> args = new ArrayList<>();
                        sql.append("SELECT e.id, e.name, e.category, e.category_title, e.publisher, ")
                                .append("e.format, e.format_norm, e.url, e.latest_url, e.snapshot_seen, ")
                                .append("e.latest_snapshot, e.effective_bytes, e.cadence, e.avg_label, ")
                                .append("e.license, e.status, e.notes, e.tiers_csv, e.tags_csv ")
                                .append("FROM entries_fts f JOIN entries e ON e.id = f.id ")
                                .append("WHERE entries_fts MATCH ? ");
                        args.add(fts);
                        if (!cat.isEmpty()) {
                            sql.append("AND e.category = ? ");
                            args.add(cat);
                        }
                        sql.append("ORDER BY bm25(entries_fts) LIMIT ?");
                        args.add(String.valueOf(cap));
                        c = conn.rawQuery(sql.toString(), args.toArray(new String[0]));
                        mode = "sqlite_fts5";
                    } catch (Exception ignoredFts) {
                        if (c != null) {
                            c.close();
                            c = null;
                        }
                    }
                }
            }

            if (c == null) {
                StringBuilder sql = new StringBuilder();
                List<String> args = new ArrayList<>();
                sql.append("SELECT id, name, category, category_title, publisher, ")
                        .append("format, format_norm, url, latest_url, snapshot_seen, ")
                        .append("latest_snapshot, effective_bytes, cadence, avg_label, ")
                        .append("license, status, notes, tiers_csv, tags_csv ")
                        .append("FROM entries WHERE 1=1 ");
                if (!cat.isEmpty()) {
                    sql.append("AND category = ? ");
                    args.add(cat);
                }
                if (!q.isEmpty()) {
                    String like = "%" + q.toLowerCase(Locale.US) + "%";
                    sql.append("AND (LOWER(id) LIKE ? OR LOWER(name) LIKE ? OR LOWER(COALESCE(publisher,'')) LIKE ? ")
                            .append("OR LOWER(COALESCE(notes,'')) LIKE ? OR LOWER(COALESCE(tags_csv,'')) LIKE ?) ");
                    args.add(like);
                    args.add(like);
                    args.add(like);
                    args.add(like);
                    args.add(like);
                }
                sql.append("ORDER BY name COLLATE NOCASE ASC LIMIT ?");
                args.add(String.valueOf(cap));
                c = conn.rawQuery(sql.toString(), args.toArray(new String[0]));
            }

            while (c.moveToNext()) {
                JSONObject row = new JSONObject();
                row.put("id", safeStr(c, 0));
                row.put("name", safeStr(c, 1));
                row.put("category", safeStr(c, 2));
                row.put("category_title", safeStr(c, 3));
                row.put("publisher", safeStr(c, 4));
                row.put("format", safeStr(c, 5));
                row.put("format_norm", safeStr(c, 6));
                row.put("url", safeStr(c, 7));
                row.put("latest_url", safeStr(c, 8));
                row.put("snapshot_seen", safeStr(c, 9));
                row.put("latest_snapshot", safeStr(c, 10));
                long eff = c.isNull(11) ? 0L : c.getLong(11);
                row.put("effective_bytes", eff);
                row.put("size_human", eff > 0 ? VaultDetector.humanBytes(eff) : "?");
                row.put("cadence", safeStr(c, 12));
                row.put("avg_label", safeStr(c, 13));
                row.put("license", safeStr(c, 14));
                row.put("status", safeStr(c, 15));
                row.put("notes", safeStr(c, 16));
                row.put("tiers_csv", safeStr(c, 17));
                row.put("tags_csv", safeStr(c, 18));
                items.put(row);
            }
            res.put("ok", true);
            res.put("mode", mode);
            res.put("total", items.length());
            res.put("items", items);
        } catch (Exception ex) {
            lastError = "search error: " + ex.getMessage();
            try {
                res.put("ok", false);
                res.put("error", lastError);
                res.put("items", items);
                res.put("total", 0);
            } catch (Exception ignored) {
            }
        } finally {
            if (c != null) c.close();
        }
        return res;
    }

    public JSONObject getEntry(String id) {
        JSONObject res = new JSONObject();
        SQLiteDatabase conn = open();
        if (conn == null || id == null) return res;
        Cursor c = null;
        try {
            c = conn.rawQuery(
                    "SELECT id, name, category, category_title, publisher, format, url, latest_url, "
                            + "snapshot_seen, latest_snapshot, effective_bytes, cadence, license, status, notes "
                            + "FROM entries WHERE id = ? LIMIT 1",
                    new String[]{id}
            );
            if (c.moveToFirst()) {
                res.put("id", safeStr(c, 0));
                res.put("name", safeStr(c, 1));
                res.put("category", safeStr(c, 2));
                res.put("category_title", safeStr(c, 3));
                res.put("publisher", safeStr(c, 4));
                res.put("format", safeStr(c, 5));
                res.put("url", safeStr(c, 6));
                res.put("latest_url", safeStr(c, 7));
                res.put("snapshot_seen", safeStr(c, 8));
                res.put("latest_snapshot", safeStr(c, 9));
                res.put("effective_bytes", c.isNull(10) ? 0L : c.getLong(10));
                res.put("cadence", safeStr(c, 11));
                res.put("license", safeStr(c, 12));
                res.put("status", safeStr(c, 13));
                res.put("notes", safeStr(c, 14));
            }
        } catch (Exception ex) {
            lastError = "entry error: " + ex.getMessage();
        } finally {
            if (c != null) c.close();
        }
        return res;
    }

    public JSONObject readAgentRegistry(File vaultDir) {
        JSONObject out = new JSONObject();
        try {
            out.put("ok", true);
            if (vaultDir == null) return out;
            File reg = new File(vaultDir, "ai/agents/registry.json");
            if (reg.exists() && reg.length() < 2_000_000) {
                String txt = readSmallFile(reg);
                out.put("provisioned", true);
                out.put("registry", new JSONObject(txt));
            } else {
                out.put("provisioned", false);
            }
            File soul = new File(vaultDir, "ai/agents/SOUL.md");
            out.put("soul_present", soul.exists());
        } catch (Exception ex) {
            try {
                out.put("ok", false);
                out.put("error", ex.getMessage());
            } catch (Exception ignored) {
            }
        }
        return out;
    }

    public static String readSmallFile(File f) throws Exception {
        byte[] buf = new byte[(int) Math.min(f.length(), 2_000_000)];
        try (FileInputStream in = new FileInputStream(f)) {
            int off = 0;
            while (off < buf.length) {
                int n = in.read(buf, off, buf.length - off);
                if (n < 0) break;
                off += n;
            }
            return new String(buf, 0, off, StandardCharsets.UTF_8);
        }
    }

    private static String safeStr(Cursor c, int idx) {
        return c.isNull(idx) ? "" : c.getString(idx);
    }

    private static String buildFtsQuery(String raw) {
        String[] toks = raw.replaceAll("[^A-Za-z0-9_\\s]", " ").trim().split("\\s+");
        StringBuilder sb = new StringBuilder();
        int count = 0;
        for (String t : toks) {
            if (t.isEmpty()) continue;
            if (count > 0) sb.append(" ");
            sb.append(t).append("*");
            count++;
            if (count >= 10) break;
        }
        return sb.toString();
    }
}
