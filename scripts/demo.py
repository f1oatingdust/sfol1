#!/usr/bin/env python3
"""SFOL 最小示例：从算子库到「剁椒滑肉豆腐」。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sfol.generation import generate_candidates
from sfol.scoring import evaluate_recipe, explain_report

KEYS = ["tofu", "pork", "duojiao"]
TEMPLATE = "duojiao"


def main() -> None:
    print("=== SFOL v0.2 最小示例：豆腐 + 肉片 + 剁椒 ===\n")
    candidates = generate_candidates(KEYS, TEMPLATE, mode="auto", count=3)
    for idx, cand in enumerate(candidates, start=1):
        print(f"[{idx}] {cand['name']} · 模式 {cand['mode']}")
        print("    算子链：" + " → ".join(c["symbol"] for c in cand["calls"]))
        score = cand["score"]
        print(
            f"    总分 {score['total']:.1f} | 色 {score['channels']['color']:.1f} "
            f"香 {score['channels']['aroma']:.1f} 味 {score['channels']['taste']:.1f} "
            f"| 新颖度 {score['novelty']:.2f} | 违规 {len(score['violations'])}"
        )
        print(f"    {cand['explanation']}\n")

    best = candidates[0]
    report, result = evaluate_recipe(
        best["name"], KEYS, best["calls"], TEMPLATE, check_feasibility=True
    )
    print("=== 逐算子归因 ===")
    for attr in report.attribution:
        print(f"  {attr['symbol']:<15} 色 {attr['color']:+6.2f}  香 {attr['aroma']:+6.2f}  味 {attr['taste']:+6.2f}")
    print("\n=== 终态摘要 ===")
    for key, st in result.final_states.items():
        print(f"  {key:<12} 熟度 {st.done:.2f}  水分 {st.water:.2f}  质构 {st.texture.label}  均匀度 {st.color_uniformity:.2f}")
    print("\n=== 结构化报告（节选） ===")
    print(json.dumps({"total": report.total, "channels": report.channels, "novelty": report.novelty}, ensure_ascii=False, indent=2))

    print("\n=== v0.2 个体化营养约束示例（低钠严格模式） ===")
    low_na = generate_candidates(
        ["bok_choy", "egg"], "qingchao", mode="auto", count=2,
        profile={"diet": "low_sodium", "strict_nutrition": True},
    )
    for cand in low_na:
        nut = cand["score"]["nutrition"]
        print(
            f"  {cand['name']} · 钠 {nut['sodium_mg']:.0f}/{nut['limits']['sodium_limit_mg']:.0f}mg · "
            f"脂肪 {nut['fat_g']:.1f}g · 合规 {nut['compliant']}"
        )


if __name__ == "__main__":
    main()
