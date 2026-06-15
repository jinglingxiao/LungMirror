"""
LungMirror 数据库模块
- SQLite 数据库操作封装
- 管理每日记录、健康快照、用户配置
"""

import sqlite3
from pathlib import Path
from typing import Optional

from config import get_data_dir


class Database:
    """SQLite 数据库管理器"""

    def __init__(self, db_path: Optional[str] = None):
        if db_path is None:
            data_dir = get_data_dir()
            db_path = str(data_dir / "lungmirror.db")

        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_tables()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_tables(self):
        conn = self._get_conn()
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS daily_records (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    record_date TEXT NOT NULL UNIQUE,
                    cigarettes  INTEGER NOT NULL DEFAULT 0,
                    health_score REAL NOT NULL,
                    streak_days INTEGER NOT NULL DEFAULT 0,
                    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS health_snapshots (
                    snapshot_date TEXT PRIMARY KEY,
                    score REAL NOT NULL,
                    lung_color TEXT,
                    status_text TEXT
                );

                CREATE TABLE IF NOT EXISTS user_config (
                    key   TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
            """)
            conn.commit()
        finally:
            conn.close()

    def insert_record(self, record_date: str, cigarettes: int,
                      health_score: float, streak_days: int):
        """插入每日记录，日期重复则忽略"""
        conn = self._get_conn()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO daily_records "
                "(record_date, cigarettes, health_score, streak_days) "
                "VALUES (?, ?, ?, ?)",
                (record_date, cigarettes, health_score, streak_days),
            )
            conn.commit()
        finally:
            conn.close()

    def get_record(self, record_date: str) -> Optional[dict]:
        """按日期获取记录"""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM daily_records WHERE record_date = ?",
                (record_date,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def get_latest_record(self) -> Optional[dict]:
        """获取最近一条记录"""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM daily_records ORDER BY record_date DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def get_records_range(self, start_date: str, end_date: str) -> list[dict]:
        """获取日期范围内的记录"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM daily_records "
                "WHERE record_date BETWEEN ? AND ? ORDER BY record_date",
                (start_date, end_date),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_all_records(self) -> list[dict]:
        """获取所有记录，按日期排序"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM daily_records ORDER BY record_date"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def calculate_streak(self, as_of_date: str) -> int:
        """计算截至指定日期的连续零吸烟天数"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT record_date, cigarettes FROM daily_records "
                "WHERE record_date <= ? ORDER BY record_date DESC",
                (as_of_date,),
            ).fetchall()

            streak = 0
            for row in rows:
                if row["cigarettes"] == 0:
                    streak += 1
                else:
                    break
            return streak
        finally:
            conn.close()

    def get_missing_dates(self, quit_date: str = None) -> list[str]:
        """
        检测从 quit_date 到今天缺失记录的日期列表

        返回没有记录的日期字符串列表（按时间升序），
        不自动补录，由用户手动决定如何处理。
        """
        if not quit_date:
            try:
                from config import load_config
                cfg = load_config()
                quit_date = cfg.get("quit_date")
            except Exception:
                pass

        if not quit_date:
            return []

        from datetime import date, timedelta

        start = date.fromisoformat(quit_date)
        today = date.today()

        # 获取已有记录的日期集合
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT record_date FROM daily_records"
            ).fetchall()
            existing = {r["record_date"] for r in rows}
        finally:
            conn.close()

        # 收集缺失日期
        missing = []
        current = start
        while current <= today:
            ds = current.isoformat()
            if ds not in existing:
                missing.append(ds)
            current += timedelta(days=1)

        return missing

    def upsert_record(self, record_date: str, cigarettes: int,
                      health_score: float, streak_days: int):
        """插入或更新每日记录（补录时允许覆盖）"""
        conn = self._get_conn()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO daily_records "
                "(record_date, cigarettes, health_score, streak_days) "
                "VALUES (?, ?, ?, ?)",
                (record_date, cigarettes, health_score, streak_days),
            )
            conn.commit()
        finally:
            conn.close()

    def get_total_cigarettes_avoided(self, daily_avg: int = 0,
                                      quit_date: str = None) -> int:
        """
        计算累计少抽的香烟数

        逻辑：
        1. 从 config.json 获取日均吸烟量（用户在引导时填写的 daily_cigarettes）
        2. 从 quit_date（戒烟日期）到今天，逐日计算
        3. 有记录的天用记录值，无记录的天默认 0 支（戒烟期间默认没抽）
        4. 每天少吸 = daily_avg - 当天实际吸烟数（若 > 0）
        """
        # ── 1) 获取日均吸烟量 ──
        # 优先使用传入的 daily_avg，否则尝试从 config.json 读取
        if daily_avg <= 0:
            try:
                from config import load_config
                cfg = load_config()
                daily_avg = cfg.get("daily_cigarettes", 0)
            except Exception:
                pass

        if daily_avg <= 0:
            return 0

        # ── 2) 获取戒烟日期 ──
        if not quit_date:
            try:
                from config import load_config
                cfg = load_config()
                quit_date = cfg.get("quit_date")
            except Exception:
                pass

        if not quit_date:
            # 没有戒烟日期，用最早的记录日期
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT MIN(record_date) FROM daily_records"
                ).fetchone()
                if row and row[0]:
                    quit_date = row[0]
            finally:
                conn.close()

        if not quit_date:
            return 0

        # ── 3) 构建记录查找表 ──
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT record_date, cigarettes FROM daily_records"
            ).fetchall()
            record_map = {r["record_date"]: r["cigarettes"] for r in rows}
        finally:
            conn.close()

        # ── 4) 从 quit_date 到今天逐日计算 ──
        from datetime import date, timedelta
        start = date.fromisoformat(quit_date)
        today = date.today()
        total_avoided = 0
        current = start
        while current <= today:
            date_str = current.isoformat()
            actual = record_map.get(date_str, 0)  # 无记录默认 0（戒烟中）
            avoided = daily_avg - actual
            if avoided > 0:
                total_avoided += avoided
            current += timedelta(days=1)

        return total_avoided

    def set_user_config(self, key: str, value: str):
        """设置用户配置项"""
        conn = self._get_conn()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO user_config (key, value) VALUES (?, ?)",
                (key, value),
            )
            conn.commit()
        finally:
            conn.close()

    def get_user_config(self, key: str, default: str = "") -> str:
        """获取用户配置项"""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT value FROM user_config WHERE key = ?",
                (key,),
            ).fetchone()
            return row["value"] if row else default
        finally:
            conn.close()

    def insert_snapshot(self, snapshot_date: str, score: float,
                        lung_color: str, status_text: str):
        """插入健康快照，日期重复则替换"""
        conn = self._get_conn()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO health_snapshots "
                "(snapshot_date, score, lung_color, status_text) "
                "VALUES (?, ?, ?, ?)",
                (snapshot_date, score, lung_color, status_text),
            )
            conn.commit()
        finally:
            conn.close()

    def get_snapshots_range(self, start_date: str, end_date: str) -> list[dict]:
        """获取日期范围内的健康快照（用于趋势图）"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM health_snapshots "
                "WHERE snapshot_date BETWEEN ? AND ? ORDER BY snapshot_date",
                (start_date, end_date),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
