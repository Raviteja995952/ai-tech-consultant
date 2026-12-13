import path from "node:path";
import { fileURLToPath } from "node:url";
import dotenv from "dotenv";

const here = path.dirname(fileURLToPath(import.meta.url));
export const SERVICE_DIR = path.resolve(here, "..");
export const ROOT = path.resolve(SERVICE_DIR, "../..");
dotenv.config({ path: path.join(ROOT, ".env") });

export const env = (k: string, d = "") => (process.env[k] ?? d).trim();
export const dbPath = () => {
  // Vercel's deployment filesystem is read-only; use ephemeral /tmp there.
  if (process.env.VERCEL && !process.env.INBOX_DB_PATH) return "/tmp/inbox.db";
  const p = env("INBOX_DB_PATH", "data/inbox.db");
  return path.isAbsolute(p) ? p : path.join(ROOT, p);
};
