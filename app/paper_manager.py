"""
试卷管理模块
使用 SQLite 管理已下载试卷的元数据
"""
import sqlite3
import time
from pathlib import Path

from . import config


SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    source TEXT,
    subject TEXT,
    grade TEXT,               -- 年级：高一/高二/高三/初一...
    version TEXT,             -- 版本：人教版/苏教版/北师大版/沪教版...
    volume TEXT,              -- 分卷：上册/下册/必修一...
    year TEXT,                -- 年份：2024/2025
    fmt TEXT,
    size TEXT,
    archive_path TEXT,        -- 下载的压缩包路径
    extract_path TEXT,        -- 解压目录
    status TEXT DEFAULT 'downloading', -- downloading / downloaded / extracted / failed / managed
    download_url TEXT,
    gid TEXT,                 -- aria2 任务 ID（用于暂停/继续/重试）
    created_at INTEGER,
    note TEXT
);
CREATE INDEX IF NOT EXISTS idx_papers_title ON papers(title);
CREATE INDEX IF NOT EXISTS idx_papers_status ON papers(status);
CREATE INDEX IF NOT EXISTS idx_papers_grade ON papers(grade);
CREATE INDEX IF NOT EXISTS idx_papers_version ON papers(version);
"""


def _migrate(conn):
    """简单迁移：若老库缺字段则补列"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(papers)").fetchall()}
    for col, ddl in [("version", "ALTER TABLE papers ADD COLUMN version TEXT"),
                     ("volume", "ALTER TABLE papers ADD COLUMN volume TEXT"),
                     ("gid", "ALTER TABLE papers ADD COLUMN gid TEXT")]:
        if col not in cols:
            conn.execute(ddl)


class PaperManager:
    def __init__(self, db_path: str = None):
        config.ensure_dirs()
        self.db_path = db_path or str(config.DB_PATH)
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._conn() as c:
            c.executescript(SCHEMA)
            _migrate(c)

    # ---------- CRUD ----------
    def add(self, paper: dict) -> int:
        paper.setdefault("created_at", int(time.time()))
        cols = ["title", "source", "subject", "grade", "version", "volume", "year", "fmt", "size",
                "archive_path", "extract_path", "status", "download_url", "gid", "created_at", "note"]
        vals = [paper.get(k) for k in cols]
        with self._conn() as c:
            cur = c.execute(
                f"INSERT INTO papers ({','.join(cols)}) VALUES ({','.join(['?']*len(cols))})",
                vals,
            )
            return cur.lastrowid

    def update(self, paper_id: int, **fields):
        if not fields:
            return
        sets = ", ".join(f"{k}=?" for k in fields)
        with self._conn() as c:
            c.execute(f"UPDATE papers SET {sets} WHERE id=?", (*fields.values(), paper_id))

    def delete(self, paper_id: int, delete_files: bool = False):
        paper_id = int(paper_id)
        with self._conn() as c:
            row = c.execute("SELECT archive_path, extract_path FROM papers WHERE id=?", (paper_id,)).fetchone()
            if not row:
                return
            if delete_files:
                for p in (row["archive_path"], row["extract_path"]):
                    if p:
                        self._safe_delete(p)
            c.execute("DELETE FROM papers WHERE id=?", (paper_id,))

    @staticmethod
    def _safe_delete(path_str: str):
        p = Path(path_str)
        try:
            if p.is_file():
                p.unlink(missing_ok=True)
            elif p.is_dir():
                import shutil
                shutil.rmtree(p, ignore_errors=True)
        except Exception as e:
            print(f"删除文件失败 {path_str}: {e}")

    def list_all(self, keyword: str = "", status: str = "") -> list[dict]:
        sql = "SELECT * FROM papers WHERE 1=1"
        args = []
        if keyword:
            sql += " AND title LIKE ?"
            args.append(f"%{keyword}%")
        if status:
            sql += " AND status = ?"
            args.append(status)
        sql += " ORDER BY created_at DESC"
        with self._conn() as c:
            rows = c.execute(sql, args).fetchall()
            return [dict(r) for r in rows]

    def get(self, paper_id: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM papers WHERE id=?", (paper_id,)).fetchone()
            return dict(row) if row else None
