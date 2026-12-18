"""
JARVIS SQLite Database Manager
Provides persistent storage for conversations, messages, settings, and automation event logs.
"""

import sqlite3
import datetime
import uuid
import json
import os
from pathlib import Path
from typing import List, Dict, Any, Optional
from utils.logger import logger
from utils.config import config

class DatabaseManager:
    """Manages SQLite database connections and transactions for JARVIS."""

    def __init__(self, db_path: Optional[Path] = None):
        if os.environ.get("VERCEL"):
            self.db_path = Path("/tmp") / "jarvis.db"
        else:
            self.db_path = db_path or config.db_path
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_db()
        except Exception as e:
            logger.warning(f"Could not initialize disk DB, falling back to memory: {e}")
            self.db_path = Path(":memory:")
            self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        """Returns a connection configured for row dictionaries."""
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        """Initializes tables and indexes."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                
                # Users table
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS users (
                        id TEXT PRIMARY KEY,
                        username TEXT UNIQUE NOT NULL,
                        email TEXT UNIQUE,
                        password_hash TEXT NOT NULL,
                        salt TEXT NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)

                # Sessions table
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS sessions (
                        token TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        expires_at TEXT NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                    )
                """)

                # User Preference Memory table
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS user_preferences (
                        user_id TEXT PRIMARY KEY,
                        preferred_language TEXT DEFAULT 'English',
                        explanation_style TEXT DEFAULT 'balanced',
                        interests TEXT DEFAULT '',
                        memory_enabled INTEGER DEFAULT 1,
                        custom_notes TEXT DEFAULT '',
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)

                # Conversations table
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS conversations (
                        id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL DEFAULT 'local_default',
                        title TEXT NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)

                # Auto-migrate existing conversations table if user_id column missing
                cursor.execute("PRAGMA table_info(conversations)")
                conv_cols = {row["name"] for row in cursor.fetchall()}
                if "user_id" not in conv_cols:
                    cursor.execute("ALTER TABLE conversations ADD COLUMN user_id TEXT NOT NULL DEFAULT 'local_default'")

                # Documents & RAG Chunks tables
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS documents (
                        id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL DEFAULT 'local_default',
                        filename TEXT NOT NULL,
                        file_type TEXT NOT NULL,
                        chunk_count INTEGER DEFAULT 0,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)

                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS document_chunks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        document_id TEXT NOT NULL,
                        user_id TEXT NOT NULL DEFAULT 'local_default',
                        page_num INTEGER DEFAULT 1,
                        content TEXT NOT NULL,
                        embedding_json TEXT NOT NULL,
                        FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
                    )
                """)

                # Usage & Evaluation Metrics Logs
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS usage_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id TEXT NOT NULL DEFAULT 'local_default',
                        model TEXT NOT NULL,
                        latency_ms REAL DEFAULT 0,
                        tokens_est INTEGER DEFAULT 0,
                        status TEXT NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)

                # Messages table
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        conversation_id TEXT NOT NULL,
                        sender TEXT NOT NULL, -- 'user' or 'jarvis' or 'system'
                        content TEXT NOT NULL,
                        intent TEXT,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                    )
                """)

                # Settings table (Key-Value)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS settings (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)

                # Automation Activity Logs
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS automation_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        action_type TEXT NOT NULL,
                        target TEXT NOT NULL,
                        status TEXT NOT NULL, -- 'success', 'denied', 'error'
                        details TEXT,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)

                # Indexes
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conversation_id)")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_msg_time ON messages(timestamp)")
                
                conn.commit()
                logger.info(f"Database initialized successfully at {self.db_path}")
        except Exception as e:
            logger.error(f"Failed to initialize database: {e}")
            raise

    # =========================================================================
    # Conversation Methods
    # =========================================================================

    def create_conversation(self, title: str = "New Conversation", user_id: str = "local_default") -> str:
        """Creates a new conversation session and returns its ID."""
        conv_id = str(uuid.uuid4())
        try:
            now_iso = datetime.datetime.now().isoformat()
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO conversations (id, user_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (conv_id, user_id, title, now_iso, now_iso)
                )
                conn.commit()
            return conv_id
        except Exception as e:
            logger.error(f"Failed to create conversation: {e}")
            return conv_id

    def list_conversations(self, limit: int = 50, user_id: str = "local_default") -> List[Dict[str, Any]]:
        """Lists conversations sorted by last update, isolated per user_id."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, user_id, title, created_at, updated_at FROM conversations "
                    "WHERE user_id = ? ORDER BY updated_at DESC LIMIT ?",
                    (user_id, limit)
                )
                rows = cursor.fetchall()
                return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Failed to list conversations: {e}")
            return []

    def get_conversation_owner(self, conversation_id: str) -> Optional[str]:
        """Returns the user_id owning a conversation, or None if not found."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT user_id FROM conversations WHERE id = ?", (conversation_id,))
                row = cursor.fetchone()
                return row["user_id"] if row else None
        except Exception:
            return None

    def get_conversation_messages(self, conversation_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Fetches messages belonging to a conversation."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, conversation_id, sender, content, intent, timestamp "
                    "FROM messages WHERE conversation_id = ? ORDER BY id ASC LIMIT ?",
                    (conversation_id, limit)
                )
                rows = cursor.fetchall()
                return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Failed to get messages for conversation {conversation_id}: {e}")
            return []

    def add_message(self, conversation_id: str, sender: str, content: str, intent: Optional[str] = None, user_id: str = "local_default") -> int:
        """Adds a message to a conversation and updates conversation timestamp."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                
                # Check if conversation exists; create if not
                cursor.execute("SELECT id FROM conversations WHERE id = ?", (conversation_id,))
                if not cursor.fetchone():
                    title = (content[:35] + "...") if len(content) > 35 else content
                    cursor.execute(
                        "INSERT INTO conversations (id, user_id, title) VALUES (?, ?, ?)",
                        (conversation_id, user_id, title or "Session")
                    )

                now_iso = datetime.datetime.now().isoformat()
                cursor.execute(
                    "INSERT INTO messages (conversation_id, sender, content, intent, timestamp) VALUES (?, ?, ?, ?, ?)",
                    (conversation_id, sender, content, intent, now_iso)
                )
                msg_id = cursor.lastrowid
                
                cursor.execute(
                    "UPDATE conversations SET updated_at = ? WHERE id = ?",
                    (now_iso, conversation_id)
                )
                conn.commit()
                return msg_id or 0
        except Exception as e:
            logger.error(f"Failed to add message: {e}")
            return 0

    def update_conversation_title(self, conversation_id: str, title: str, user_id: str = "local_default") -> bool:
        """Updates conversation title if owned by user_id."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE conversations SET title = ? WHERE id = ? AND user_id = ?",
                    (title, conversation_id, user_id)
                )
                conn.commit()
                return cursor.rowcount > 0
        except Exception as e:
            logger.error(f"Failed to rename conversation: {e}")
            return False

    def delete_messages_from(self, conversation_id: str, min_message_id: int) -> bool:
        """Deletes messages with id >= min_message_id (used for edit/resend and regenerate)."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "DELETE FROM messages WHERE conversation_id = ? AND id >= ?",
                    (conversation_id, min_message_id)
                )
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"Failed to truncate messages: {e}")
            return False

    def delete_conversation(self, conversation_id: str, user_id: Optional[str] = None) -> bool:
        """Deletes a conversation and all its messages (optionally enforcing user_id ownership)."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                if user_id:
                    cursor.execute("SELECT id FROM conversations WHERE id = ? AND user_id = ?", (conversation_id, user_id))
                    if not cursor.fetchone():
                        return False
                cursor.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation_id,))
                cursor.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
                conn.commit()
                logger.info(f"Deleted conversation {conversation_id}")
                return True
        except Exception as e:
            logger.error(f"Failed to delete conversation {conversation_id}: {e}")
            return False

    def clear_all_conversations(self, user_id: Optional[str] = None) -> bool:
        """Wipes conversations and messages (for a specific user if user_id is given)."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                if user_id:
                    cursor.execute(
                        "DELETE FROM messages WHERE conversation_id IN (SELECT id FROM conversations WHERE user_id = ?)",
                        (user_id,)
                    )
                    cursor.execute("DELETE FROM conversations WHERE user_id = ?", (user_id,))
                else:
                    cursor.execute("DELETE FROM messages")
                    cursor.execute("DELETE FROM conversations")
                conn.commit()
                logger.info("Cleared conversation history")
                return True
        except Exception as e:
            logger.error(f"Failed to clear conversations: {e}")
            return False

    def search_messages(self, query: str, limit: int = 20, user_id: str = "local_default") -> List[Dict[str, Any]]:
        """Searches across a user's conversation history for keywords."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT m.id, m.conversation_id, m.sender, m.content, m.timestamp, c.title "
                    "FROM messages m JOIN conversations c ON m.conversation_id = c.id "
                    "WHERE c.user_id = ? AND m.content LIKE ? ORDER BY m.timestamp DESC LIMIT ?",
                    (user_id, f"%{query}%", limit)
                )
                rows = cursor.fetchall()
                return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Error searching messages: {e}")
            return []

    # =========================================================================
    # Settings & Preferences
    # =========================================================================

    def set_setting(self, key: str, value: Any) -> bool:
        """Saves a key-value setting."""
        try:
            val_str = json.dumps(value) if not isinstance(value, str) else value
            now_iso = datetime.datetime.now().isoformat()
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                    (key, val_str, now_iso)
                )
                conn.commit()
            return True
        except Exception as e:
            logger.error(f"Failed to set setting {key}: {e}")
            return False

    def get_setting(self, key: str, default: Any = None) -> Any:
        """Retrieves a setting by key."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT value FROM settings WHERE key = ?", (key,))
                row = cursor.fetchone()
                if row:
                    val_str = row["value"]
                    try:
                        return json.loads(val_str)
                    except Exception:
                        return val_str
                return default
        except Exception as e:
            logger.error(f"Failed to get setting {key}: {e}")
            return default

    # =========================================================================
    # Automation Activity Log
    # =========================================================================

    def log_automation(self, action_type: str, target: str, status: str, details: Optional[str] = None):
        """Logs an automation execution event for safety tracking."""
        try:
            now_iso = datetime.datetime.now().isoformat()
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO automation_logs (action_type, target, status, details, timestamp) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (action_type, target, status, details or "", now_iso)
                )
                conn.commit()
        except Exception as e:
            logger.error(f"Failed to log automation activity: {e}")

    # =========================================================================
    # Multi-User Authentication & Sessions
    # =========================================================================

    def create_user(self, username: str, email: Optional[str], password_hash: str, salt: str) -> Optional[str]:
        """Creates a new user account and returns its user_id."""
        user_id = str(uuid.uuid4())
        try:
            now_iso = datetime.datetime.now().isoformat()
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO users (id, username, email, password_hash, salt, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (user_id, username.strip(), (email or "").strip() or None, password_hash, salt, now_iso)
                )
                cursor.execute(
                    "INSERT OR IGNORE INTO user_preferences (user_id, updated_at) VALUES (?, ?)",
                    (user_id, now_iso)
                )
                conn.commit()
            return user_id
        except sqlite3.IntegrityError:
            return None
        except Exception as e:
            logger.error(f"Failed to create user: {e}")
            return None

    def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        """Fetches user record by username."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (username.strip(),))
                row = cursor.fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"Failed to fetch user: {e}")
            return None

    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Fetches safe user profile (excluding password hash/salt)."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id, username, email, created_at FROM users WHERE id = ?", (user_id,))
                row = cursor.fetchone()
                return dict(row) if row else None
        except Exception:
            return None

    def create_session(self, token: str, user_id: str, expires_at: str) -> bool:
        """Persists a session token."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO sessions (token, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
                    (token, user_id, expires_at, datetime.datetime.now().isoformat())
                )
                conn.commit()
            return True
        except Exception as e:
            logger.error(f"Failed to create session: {e}")
            return False

    def get_session(self, token: str) -> Optional[Dict[str, Any]]:
        """Retrieves an active session by token."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT token, user_id, expires_at FROM sessions WHERE token = ?", (token,))
                row = cursor.fetchone()
                return dict(row) if row else None
        except Exception:
            return None

    def delete_session(self, token: str) -> bool:
        """Invalidates a session token (logout)."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM sessions WHERE token = ?", (token,))
                conn.commit()
            return True
        except Exception:
            return False

    # =========================================================================
    # User Preference Memory (Isolated per User)
    # =========================================================================

    def get_user_preferences(self, user_id: str = "local_default") -> Dict[str, Any]:
        """Retrieves a user's preference memory."""
        default_prefs = {
            "user_id": user_id,
            "preferred_language": "English",
            "explanation_style": "balanced",
            "interests": "",
            "memory_enabled": True,
            "custom_notes": "",
        }
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM user_preferences WHERE user_id = ?", (user_id,))
                row = cursor.fetchone()
                if row:
                    data = dict(row)
                    data["memory_enabled"] = bool(data.get("memory_enabled", 1))
                    return data
                return default_prefs
        except Exception:
            return default_prefs

    def update_user_preferences(self, user_id: str, **kwargs) -> bool:
        """Creates or updates user preference memory."""
        try:
            current = self.get_user_preferences(user_id)
            lang = kwargs.get("preferred_language", current["preferred_language"])
            style = kwargs.get("explanation_style", current["explanation_style"])
            interests = kwargs.get("interests", current["interests"])
            mem_enabled = 1 if kwargs.get("memory_enabled", current["memory_enabled"]) else 0
            notes = kwargs.get("custom_notes", current["custom_notes"])
            now_iso = datetime.datetime.now().isoformat()

            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    INSERT INTO user_preferences (user_id, preferred_language, explanation_style, interests, memory_enabled, custom_notes, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        preferred_language = excluded.preferred_language,
                        explanation_style = excluded.explanation_style,
                        interests = excluded.interests,
                        memory_enabled = excluded.memory_enabled,
                        custom_notes = excluded.custom_notes,
                        updated_at = excluded.updated_at
                    """,
                    (user_id, lang, style, interests, mem_enabled, notes, now_iso)
                )
                conn.commit()
            return True
        except Exception as e:
            logger.error(f"Failed to update user preferences: {e}")
            return False

    # =========================================================================
    # Document Storage & RAG Chunks (Isolated per User)
    # =========================================================================

    def save_document_chunks(self, user_id: str, filename: str, file_type: str, chunks: List[Dict[str, Any]]) -> str:
        """Stores an uploaded document and its embedded chunks for a specific user."""
        doc_id = str(uuid.uuid4())
        try:
            now_iso = datetime.datetime.now().isoformat()
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO documents (id, user_id, filename, file_type, chunk_count, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (doc_id, user_id, filename, file_type, len(chunks), now_iso)
                )
                for chunk in chunks:
                    cursor.execute(
                        "INSERT INTO document_chunks (document_id, user_id, page_num, content, embedding_json) VALUES (?, ?, ?, ?, ?)",
                        (
                            doc_id,
                            user_id,
                            int(chunk.get("page_num", 1)),
                            chunk["content"],
                            json.dumps(chunk["embedding"]),
                        )
                    )
                conn.commit()
            return doc_id
        except Exception as e:
            logger.error(f"Failed to save document chunks: {e}")
            raise

    def list_documents(self, user_id: str = "local_default") -> List[Dict[str, Any]]:
        """Lists uploaded documents belonging strictly to user_id."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, filename, file_type, chunk_count, created_at FROM documents WHERE user_id = ? ORDER BY created_at DESC",
                    (user_id,)
                )
                return [dict(row) for row in cursor.fetchall()]
        except Exception:
            return []

    def get_user_chunks(self, user_id: str = "local_default") -> List[Dict[str, Any]]:
        """Retrieves all document chunks belonging strictly to user_id."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT c.id, c.document_id, c.page_num, c.content, c.embedding_json, d.filename
                    FROM document_chunks c
                    JOIN documents d ON c.document_id = d.id
                    WHERE c.user_id = ?
                    """,
                    (user_id,)
                )
                return [dict(row) for row in cursor.fetchall()]
        except Exception:
            return []

    def delete_document(self, document_id: str, user_id: str) -> bool:
        """Deletes a document and its chunks if owned by user_id."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id FROM documents WHERE id = ? AND user_id = ?", (document_id, user_id))
                if not cursor.fetchone():
                    return False
                cursor.execute("DELETE FROM document_chunks WHERE document_id = ? AND user_id = ?", (document_id, user_id))
                cursor.execute("DELETE FROM documents WHERE id = ? AND user_id = ?", (document_id, user_id))
                conn.commit()
            return True
        except Exception:
            return False

    # =========================================================================
    # Usage & Latency Monitoring
    # =========================================================================

    def log_usage(self, user_id: str, model: str, latency_ms: float, tokens_est: int, status: str):
        """Records request latency and usage metrics without storing sensitive text."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO usage_logs (user_id, model, latency_ms, tokens_est, status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (user_id, model, round(latency_ms, 2), tokens_est, status, datetime.datetime.now().isoformat())
                )
                conn.commit()
        except Exception:
            pass


# Global database manager instance
db = DatabaseManager()
