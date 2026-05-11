#!/usr/bin/env python3
"""
Migration: Add access_status column to users table and create invite_codes table.

Run: python scripts/migrate_add_access_status.py

Supports SQLite and PostgreSQL. Safe to run multiple times (idempotent).
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from sqlalchemy import text
from finagent.storage.database import init_db, get_engine


async def migrate():
    await init_db()
    engine = get_engine()

    async with engine.begin() as conn:
        # Detect database type
        dialect = engine.dialect.name
        print(f"Database: {dialect}")

        # Check if access_status column exists
        if dialect == "sqlite":
            result = await conn.execute(text("PRAGMA table_info(users)"))
            columns = [row[1] for row in result.fetchall()]
        else:  # PostgreSQL
            result = await conn.execute(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'users'"
            ))
            columns = [row[0] for row in result.fetchall()]

        # Add access_status column if missing
        if "access_status" not in columns:
            print("Adding access_status column to users table...")
            await conn.execute(text(
                "ALTER TABLE users ADD COLUMN access_status VARCHAR(20) DEFAULT 'waitlist'"
            ))
            # Activate all existing users (matching main branch behavior)
            await conn.execute(text(
                "UPDATE users SET access_status = 'active' WHERE access_status IS NULL OR access_status = 'waitlist'"
            ))
            print("✅ access_status column added, existing users activated")
        else:
            # Column exists - activate any waitlisted users (beta fix)
            result = await conn.execute(text(
                "UPDATE users SET access_status = 'active' WHERE access_status = 'waitlist'"
            ))
            print(f"✓ access_status column exists, activated {result.rowcount} waitlisted users")

        # Check if invite_codes table exists
        if dialect == "sqlite":
            result = await conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='invite_codes'"
            ))
            table_exists = result.fetchone() is not None
        else:  # PostgreSQL
            result = await conn.execute(text(
                "SELECT EXISTS (SELECT FROM information_schema.tables WHERE table_name = 'invite_codes')"
            ))
            table_exists = result.scalar()

        # Create invite_codes table if missing
        if not table_exists:
            print("Creating invite_codes table...")
            await conn.execute(text("""
                CREATE TABLE invite_codes (
                    code VARCHAR(20) PRIMARY KEY,
                    max_uses INTEGER DEFAULT 1,
                    used_count INTEGER DEFAULT 0,
                    note VARCHAR(200) DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """))
            print("✅ invite_codes table created")
        else:
            print("✓ invite_codes table already exists")

    print("\n✅ Migration complete!")


if __name__ == "__main__":
    asyncio.run(migrate())
