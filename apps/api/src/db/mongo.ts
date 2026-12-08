import mongoose from "mongoose";
import { env } from "../config/env.js";

export type DbMode = "initializing" | "mongodb_atlas" | "local_fallback";

class DatabaseState {
  mode: DbMode = "initializing";
  lastError: string | null = null;
  connected = false;

  async connect(): Promise<void> {
    if (!env.MONGODB_URI || env.MONGODB_URI.includes("<db_username>")) {
      this.mode = "local_fallback";
      this.lastError = "MONGODB_URI / MONGO_URL not configured";
      return;
    }

    try {
      await mongoose.connect(env.MONGODB_URI, {
        dbName: env.MONGODB_DB_NAME,
        serverSelectionTimeoutMS: 6000,
        connectTimeoutMS: 6000,
        socketTimeoutMS: 10000,
        maxPoolSize: 20,
      });
      this.mode = "mongodb_atlas";
      this.connected = true;
      this.lastError = null;
    } catch (err) {
      this.mode = "local_fallback";
      this.connected = false;
      this.lastError = err instanceof Error ? err.message.slice(0, 240) : String(err);
    }
  }
}

export const dbState = new DatabaseState();
