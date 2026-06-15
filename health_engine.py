"""
LungMirror 健康评分引擎
- 基于PRD的健康评分算法
- 吸烟惩罚、恢复奖励、可逆性判断
"""

import math
from typing import Optional

from database import Database


def calc_initial_health(smoking_years: int, daily_cigarettes: int) -> float:
    """计算初始健康评分（PRD 3.3.1 - 包年版本）"""
    pack_years = (daily_cigarettes / 20.0) * smoking_years
    if pack_years < 5:
        score = 95.0 - (pack_years / 5.0) * 25.0
    elif pack_years < 20:
        score = 70.0 - ((pack_years - 5) / 15.0) * 30.0
    elif pack_years < 30:
        score = 40.0 - ((pack_years - 20) / 10.0) * 20.0
    else:
        score = max(5.0, 20.0 - ((pack_years - 30) / 20.0) * 15.0)
    return round(score, 4)


class HealthEngine:
    """健康评分计算引擎"""

    def __init__(self, db: Database, config: dict):
        self.db = db
        self.config = config

    def recalculate(self, cigarettes_today: int) -> float:
        """每日健康评分重算"""
        score = self._get_current_score()
        if cigarettes_today > 0:
            score = max(0.0, score - self._smoking_penalty(cigarettes_today))
        else:
            streak = self._get_quit_streak()
            # 应用修复上限
            reversibility = self.get_reversibility_status()
            ceiling = reversibility["recovery_ceiling"]
            score = min(ceiling, score + self._recovery_bonus(streak))
        return round(score, 4)

    def _smoking_penalty(self, cigarettes: int) -> float:
        """吸烟惩罚（PRD公式）"""
        base = cigarettes * 0.042
        extra = max(0, cigarettes - 10) * 0.008
        return round(base + extra, 4)

    def _recovery_bonus(self, streak_days: int) -> float:
        """恢复奖励（PRD公式，含所有里程碑）"""
        if streak_days <= 3:
            base = 0.8
        elif streak_days <= 90:
            base = 0.5
        elif streak_days <= 365:
            base = 0.35
        else:
            base = 0.2 + 0.15 * math.log10(streak_days / 365 + 1)

        milestones = {
            1: 1.2, 3: 0.8, 7: 0.6, 30: 2.0, 60: 1.0,
            90: 1.5, 180: 2.5, 365: 4.0, 730: 2.0,
            1825: 3.0, 3650: 4.0,
        }
        extra = milestones.get(streak_days, 0.0)
        return round(base + extra, 4)

    def get_reversibility_status(self) -> dict:
        """获取可逆性状态（PRD公式）"""
        smoking_years = self.config.get("smoking_years", 0)
        daily_cigarettes = self.config.get("daily_cigarettes", 0)
        pack_years = (daily_cigarettes / 20.0) * smoking_years
        over_threshold = (daily_cigarettes >= 10 and smoking_years >= 10) or pack_years >= 20

        if not over_threshold:
            return {"reversible": True, "message": "损伤仍在可逆范围，戒烟后 2–5 年可完全修复", "recovery_ceiling": 100}
        elif pack_years < 40:
            return {"reversible": False, "message": "已有局灶性肺气肿，戒烟可阻止进展，肺功能可部分恢复", "recovery_ceiling": 75}
        else:
            return {"reversible": False, "message": "广泛器质性损伤，戒烟可终止恶化、大幅降低死亡风险", "recovery_ceiling": 55}

    def get_next_milestone(self, streak_days: int) -> tuple:
        """获取下一个里程碑"""
        milestones = [
            (1, "血氧恢复，纤毛启动"),
            (3, "尼古丁代谢完成"),
            (7, "嗅觉味觉开始恢复"),
            (30, "肺自洁功能恢复"),
            (90, "肺功能提升 5–10%"),
            (180, "肺功能提升 10–20%"),
            (365, "心血管风险降低 50%"),
            (1825, "肺癌风险降至一半"),
            (3650, "肺功能降速与健康人持平"),
        ]
        for days, desc in milestones:
            if streak_days < days:
                return days, desc
        return 3650, "已达最高修复阶段"

    def _get_current_score(self) -> float:
        """从配置或最新记录读取当前评分"""
        score = self.config.get("current_health_score", 0.0)
        if score > 0:
            return score
        record = self.db.get_latest_record()
        if record:
            return record["health_score"]
        return self.config.get("initial_health_score", 0.0)

    def _get_quit_streak(self) -> int:
        """从数据库读取戒烟连续天数"""
        record = self.db.get_latest_record()
        if record:
            return record["streak_days"]
        return 0
