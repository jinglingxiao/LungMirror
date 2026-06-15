"""
LungMirror 外部 CSV 数据同步模块
- 读取外部 CSV 吸烟记录文件（格式：日期,抽烟根数,备注）
- 与本地 SQLite 数据库同步：新增/更新记录，重算健康度
- 支持手动触发和定时自动同步
"""

import csv
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from config import load_config
from database import Database
from health_engine import HealthEngine, calc_initial_health

logger = logging.getLogger("LungMirror.csv_sync")


# 支持的日期格式列表（按优先级尝试）
_DATE_FORMATS = [
    "%Y-%m-%d",   # 2026-06-13
    "%Y/%m/%d",   # 2026/06/13
    "%Y/%-m/%-d", # 2026/6/13  (Windows Python 支持 %-m)
    "%Y年%m月%d日", # 2026年06月13日
    "%m/%d/%Y",   # 06/13/2026 (美式)
    "%d/%m/%Y",   # 13/06/2026 (欧式)
]


def _parse_date_flexible(date_str: str) -> Optional[date]:
    """
    灵活解析日期字符串，支持多种格式

    优先尝试 ISO 格式，然后依次尝试其他格式。
    对于 YYYY/M/D 这种无前导零的斜杠格式，手动替换为横线后用 fromisoformat。
    """
    date_str = date_str.strip()

    # 1. 先试 ISO 格式 YYYY-MM-DD
    try:
        return date.fromisoformat(date_str)
    except ValueError:
        pass

    # 2. 斜杠格式 YYYY/M/D 或 YYYY/MM/DD → 替换为横线
    if "/" in date_str:
        parts = date_str.split("/")
        if len(parts) == 3:
            try:
                y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
                if 1 <= m <= 12 and 1 <= d <= 31 and y > 1900:
                    return date(y, m, d)
            except (ValueError, IndexError):
                pass

    # 3. 中文格式 YYYY年M月D日
    if "年" in date_str:
        try:
            cleaned = date_str.replace("年", "-").replace("月", "-").replace("日", "")
            parts = cleaned.split("-")
            if len(parts) == 3:
                y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
                return date(y, m, d)
        except (ValueError, IndexError):
            pass

    # 4. 尝试 datetime.strptime 逐格式
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(date_str, fmt).date()
        except ValueError:
            continue

    return None


def read_csv_records(csv_path: str) -> list[dict]:
    """
    读取外部 CSV 文件，返回记录列表

    支持的 CSV 格式：
    - 日期,抽烟根数,备注
    - 日期,抽烟根数

    支持的日期格式：YYYY-MM-DD, YYYY/MM/DD, YYYY/M/D, YYYY年M月D日 等
    支持的编码：UTF-8 (BOM), UTF-8, GBK, GB18030
    抽烟根数：整数
    """
    records = []
    path = Path(csv_path)
    if not path.exists():
        logger.warning(f"CSV 文件不存在: {csv_path}")
        return records

    # 尝试多种编码（中文 Windows 常用 GBK，也支持 UTF-8 BOM 和 UTF-8）
    content = None
    for encoding in ("utf-8-sig", "utf-8", "gbk", "gb18030", "latin-1"):
        try:
            with open(path, "r", encoding=encoding) as f:
                content = f.read()
            break
        except (UnicodeDecodeError, UnicodeError):
            continue

    if content is None:
        logger.error(f"无法解码 CSV 文件: {csv_path}")
        return records

    try:
        import io
        reader = csv.DictReader(io.StringIO(content))
        for row in reader:
            try:
                # 兼容不同列名
                date_str = row.get("日期", row.get("date", "")).strip()
                cigs_str = row.get("抽烟根数", row.get("cigarettes", "0")).strip()

                if not date_str:
                    continue

                # 兼容多种日期格式：YYYY-MM-DD, YYYY/MM/DD, YYYY/M/D 等
                parsed_date = _parse_date_flexible(date_str)
                if parsed_date is None:
                    logger.warning(f"无法解析日期: {date_str}")
                    continue

                date_iso = parsed_date.isoformat()  # 统一为 YYYY-MM-DD
                cigarettes = int(cigs_str)

                records.append({
                    "date": date_iso,
                    "cigarettes": cigarettes,
                })
            except (ValueError, KeyError) as e:
                logger.warning(f"跳过无效行: {row} — {e}")
                continue
    except Exception as e:
        logger.error(f"读取 CSV 失败: {e}")

    # 按日期升序排列
    records.sort(key=lambda r: r["date"])
    return records


def sync_csv_to_db(csv_path: str, db: Database, config: dict) -> dict:
    """
    将外部 CSV 数据同步到本地数据库

    同步策略：
    1. 读取 CSV 中所有记录
    2. 对比数据库已有记录
    3. 新增：CSV 有但数据库没有的记录 → 插入并重算健康度
    4. 更新：CSV 和数据库都有，但抽烟根数不同 → 更新并重算健康度
    5. 冲突解决：以外部 CSV 为准（用户在 CSV 中修改了数据）

    返回同步结果统计：
    {
        "added": 新增记录数,
        "updated": 更新记录数,
        "skipped": 跳过记录数（无需更新）,
        "errors": 错误数,
    }
    """
    result = {"added": 0, "updated": 0, "skipped": 0, "errors": 0}

    csv_records = read_csv_records(csv_path)
    if not csv_records:
        return result

    # 构建数据库已有记录映射
    existing_records = db.get_all_records()
    existing_map = {r["record_date"]: r for r in existing_records}

    # 需要重新计算健康度的标记
    needs_recalc = False
    recalc_from = None  # 从哪个日期开始重算

    for csv_rec in csv_records:
        rec_date = csv_rec["date"]
        cigs = csv_rec["cigarettes"]
        existing = existing_map.get(rec_date)

        if existing is None:
            # 新增记录
            needs_recalc = True
            if recalc_from is None or rec_date < recalc_from:
                recalc_from = rec_date
            result["added"] += 1

        elif existing["cigarettes"] != cigs:
            # 更新记录（抽烟根数不同）
            needs_recalc = True
            if recalc_from is None or rec_date < recalc_from:
                recalc_from = rec_date
            result["updated"] += 1

        else:
            # 无需更新
            result["skipped"] += 1

    if not needs_recalc:
        return result

    # 需要重算健康度：从 recalc_from 开始，逐日重算
    _recalc_health_chain(db, config, csv_records, recalc_from)

    return result


def _recalc_health_chain(db: Database, config: dict,
                          csv_records: list[dict], from_date: str):
    """
    从 from_date 开始，逐日重算健康度并写入数据库

    逻辑：
    1. 获取 from_date 之前最近一条记录的健康度作为基准
    2. 构建 CSV 数据映射
    3. 从 from_date 逐日计算新健康度和连续戒烟天数
    4. 使用 upsert_record 写入数据库
    """
    # 构建 CSV 数据映射
    csv_map = {r["date"]: r["cigarettes"] for r in csv_records}

    # 获取基准健康度：from_date 之前最近一条记录
    base_score = _get_base_score(db, config, from_date)

    # 获取 from_date 之后所有数据库记录，也需要重算
    db_records = db.get_all_records()
    db_map = {r["record_date"]: r for r in db_records}

    # 从 from_date 到今天，逐日计算
    start = date.fromisoformat(from_date)
    today = date.today()

    current_score = base_score
    streak = _get_streak_before(db, from_date)
    current = start

    while current <= today:
        date_str = current.isoformat()

        # 优先使用 CSV 数据，其次使用数据库已有记录
        if date_str in csv_map:
            cigs = csv_map[date_str]
        elif date_str in db_map:
            cigs = db_map[date_str]["cigarettes"]
        else:
            # 没有记录的天，跳过（不自动补录）
            current += timedelta(days=1)
            continue

        # 重算健康度
        if cigs > 0:
            # 吸烟惩罚
            penalty = cigs * 0.042 + max(0, cigs - 10) * 0.008
            current_score = max(0.0, current_score - penalty)
            streak = 0
        else:
            # 恢复奖励
            streak += 1
            if streak <= 3:
                bonus = 0.8
            elif streak <= 90:
                bonus = 0.5
            elif streak <= 365:
                bonus = 0.35
            else:
                import math
                bonus = 0.2 + 0.15 * math.log10(streak / 365 + 1)

            # 里程碑奖励
            milestones = {
                1: 1.2, 3: 0.8, 7: 0.6, 30: 2.0, 60: 1.0,
                90: 1.5, 180: 2.5, 365: 4.0, 730: 2.0,
                1825: 3.0, 3650: 4.0,
            }
            bonus += milestones.get(streak, 0.0)

            # 修复上限
            from health_engine import HealthEngine
            engine = HealthEngine(db, config)
            ceiling = engine.get_reversibility_status()["recovery_ceiling"]
            current_score = min(ceiling, current_score + bonus)

        current_score = round(current_score, 4)

        # 写入数据库
        db.upsert_record(date_str, cigs, current_score, streak)

        current += timedelta(days=1)

    # 更新 config 中的当前健康度
    from config import save_config
    config["current_health_score"] = current_score
    save_config(config)

    logger.info(f"健康度重算完成: 从 {from_date} 到 {today}, 最新分数={current_score}")


def _get_base_score(db: Database, config: dict, from_date: str) -> float:
    """获取 from_date 之前最近一条记录的健康度作为基准"""
    conn = db._get_conn()
    try:
        row = conn.execute(
            "SELECT health_score FROM daily_records "
            "WHERE record_date < ? ORDER BY record_date DESC LIMIT 1",
            (from_date,),
        ).fetchone()
        if row:
            return row["health_score"]
    finally:
        conn.close()

    # 没有更早的记录，使用初始健康度
    return config.get("initial_health_score", 50.0)


def _get_streak_before(db: Database, from_date: str) -> int:
    """获取 from_date 之前的连续戒烟天数"""
    conn = db._get_conn()
    try:
        rows = conn.execute(
            "SELECT cigarettes FROM daily_records "
            "WHERE record_date < ? ORDER BY record_date DESC",
            (from_date,),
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


def get_csv_last_modified(csv_path: str) -> Optional[float]:
    """获取 CSV 文件的最后修改时间"""
    try:
        return Path(csv_path).stat().st_mtime
    except OSError:
        return None


def validate_csv_path(csv_path: str) -> tuple[bool, str]:
    """
    验证 CSV 路径是否有效

    返回 (is_valid, message)
    """
    if not csv_path:
        return False, "路径为空"

    path = Path(csv_path)
    if not path.exists():
        return False, f"文件不存在: {csv_path}"

    if not path.suffix.lower() == ".csv":
        return False, "文件格式不是 CSV"

    # 尝试读取
    try:
        records = read_csv_records(csv_path)
        if not records:
            return False, "CSV 文件为空或格式不正确"
        return True, f"找到 {len(records)} 条记录"
    except Exception as e:
        return False, f"读取失败: {e}"
