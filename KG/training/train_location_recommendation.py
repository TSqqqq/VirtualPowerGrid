"""运行最佳充电站位置推荐评估。

基于代价函数直接排序, 无需训练模型:
    cost_i = α·occupancy_rate_i + β·distance_km_i + γ·tariff_i + δ·carbon_factor_i

数据来源: 仿真数据/data/深圳充电/UrbanEVST-EVCDP-v2/
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from datasets.location_recommendation_dataset import run_recommendation_evaluation

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = PROJECT_ROOT.parent / "仿真数据" / "data" / "深圳充电" / "UrbanEVST-EVCDP-v2"


def main() -> None:
    parser = argparse.ArgumentParser(description="充电站位置推荐 (代价函数排序)")
    parser.add_argument("--inf-csv", default=str(DATA_ROOT / "inf.csv"))
    parser.add_argument("--occupancy-csv", default=str(DATA_ROOT / "occupancy.csv"))
    parser.add_argument("--e-price-csv", default=str(DATA_ROOT / "e_price.csv"))
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--candidate-k", type=int, default=20)
    parser.add_argument("--num-samples", type=int, default=100)
    parser.add_argument("--alpha", type=float, default=1.0, help="占用率权重")
    parser.add_argument("--beta", type=float, default=0.5, help="距离权重")
    parser.add_argument("--gamma", type=float, default=0.2, help="电价权重")
    parser.add_argument("--delta", type=float, default=0.2, help="碳因子权重")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--output-dir",
        default=str(PROJECT_ROOT / "processed" / "location_recommendation"),
    )
    args = parser.parse_args()

    results = run_recommendation_evaluation(
        inf_csv=args.inf_csv,
        occupancy_csv=args.occupancy_csv,
        e_price_csv=args.e_price_csv,
        top_k=args.top_k,
        candidate_k=args.candidate_k,
        num_samples=args.num_samples,
        alpha=args.alpha,
        beta=args.beta,
        gamma=args.gamma,
        delta=args.delta,
        seed=args.seed,
    )

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    with (output_dir / "recommendations.json").open("w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    # 打印摘要
    print(f"生成 {len(results)} 条推荐结果")
    print(f"权重: α={args.alpha}, β={args.beta}, γ={args.gamma}, δ={args.delta}")
    print(f"候选站数: {args.candidate_k}, Top-K: {args.top_k}")
    print(f"保存至: {output_dir}")

    # 打印前 3 条示例
    for sample in results[:3]:
        print(f"\n时刻={sample['timestamp']} 用户=({sample['user_lng']}, {sample['user_lat']})")
        for rec in sample["recommendations"]:
            print(
                f"  #{rec['rank']} station={rec['station_id']} "
                f"cost={rec['cost']:.4f} "
                f"occ={rec['occupancy_rate']:.2f} "
                f"dist={rec['distance_km']:.2f}km "
                f"tariff={rec['tariff']:.2f}"
            )


if __name__ == "__main__":
    main()
