import aiosqlite
import os
from contextlib import asynccontextmanager
from app.config import DB_PATH


@asynccontextmanager
async def get_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    try:
        yield db
    finally:
        await db.close()

async def init_db():
    async with get_db() as db:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                rank_type TEXT NOT NULL,
                title TEXT NOT NULL,
                author TEXT,
                category TEXT,
                tags TEXT,
                description TEXT,
                score REAL,
                word_count INTEGER,
                rank_position INTEGER,
                url TEXT,
                crawled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS user_preferences (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL DEFAULT 'default',
                novel_title TEXT NOT NULL,
                author TEXT,
                category TEXT,
                tags TEXT,
                rating REAL DEFAULT 0,
                is_favorite INTEGER DEFAULT 0,
                notes TEXT,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS user_taste (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL UNIQUE DEFAULT 'default',
                genres TEXT DEFAULT '[]',
                tropes TEXT DEFAULT '[]',
                protagonists TEXT DEFAULT '[]',
                plots TEXT DEFAULT '[]',
                moods TEXT DEFAULT '[]',
                custom_keywords TEXT DEFAULT '[]',
                free_text TEXT DEFAULT '',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS writing_projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                outline TEXT,
                protagonist TEXT DEFAULT '',
                world_setting TEXT DEFAULT '',
                key_plots TEXT DEFAULT '',
                style TEXT DEFAULT '通俗流畅',
                genre TEXT,
                generated_content TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS trend_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                snapshot_date TEXT NOT NULL,
                source TEXT NOT NULL,
                category_stats TEXT,
                tag_stats TEXT,
                top_genres TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_rankings_source ON rankings(source, rank_type);
            CREATE INDEX IF NOT EXISTS idx_rankings_category ON rankings(category);
            CREATE INDEX IF NOT EXISTS idx_rankings_crawled ON rankings(crawled_at DESC);
            CREATE INDEX IF NOT EXISTS idx_rankings_title ON rankings(title);
            CREATE INDEX IF NOT EXISTS idx_preferences_user ON user_preferences(user_id);
        """)
        await db.commit()

        for col in ("protagonist", "world_setting", "key_plots"):
            try:
                await db.execute(f"ALTER TABLE writing_projects ADD COLUMN {col} TEXT DEFAULT ''")
                await db.commit()
            except Exception:
                pass

        try:
            await db.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_rankings_unique
                ON rankings(source, title, author, date(crawled_at))
            """)
            await db.commit()
        except Exception:
            pass
