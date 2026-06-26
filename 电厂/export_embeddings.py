"""导出节点 embedding。

训练阶段 (multi_embed.py) 只保存了模型权重 best_model.pt (含 encoder + decoder),
但没有把每个节点算好的 embedding 向量落盘。本脚本补上这一步:

    加载 best_model.pt -> 只用各模态的 encoder -> 对全部充电事件跑一遍
    -> 得到 event / charger / station 三类 64 维向量 -> 存成 .npy + .json

与训练保持完全一致:复用 DataHelper 的特征构造与归一化, 模型结构、latent_dim、
启用的模态 (event/charger/station) 都和 multi_embed.py 对齐, 否则权重无法正确加载。

输出 (默认在 ./embeddings/ 目录):
    event_embeddings.npy     [N, 64]   每条充电事件的 event 向量
    charger_embeddings.npy   [N, 64]   关联充电桩的向量
    station_embeddings.npy   [N, 64]   关联充电站的向量
    embedding_index.json     每行向量对应的真实 KG 节点 ID (event/charger/station)
    meta.json                维度、模态、模型路径等元信息

用法:
    python export_embeddings.py
    python export_embeddings.py --kg grid_kg.json --ckpt best_model.pt --out embeddings
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np
import torch

from architecture.module import MultiModalAutoEncoder
from utils.data_helper import DataHelper
from manager import schema


# 训练时启用的模态 (与 multi_embed.py 中 input_dims 保持一致: vehicle/carbon 被注释掉)
ACTIVE_MODALITIES = ["event", "charger", "station"]


def collect_node_ids(kg: dict) -> list[dict]:
    """按 prepare_data 相同的遍历顺序, 记录每条充电事件关联的真实节点 ID。

    prepare_data 在构造特征时丢弃了节点 ID, 这里用同样的关系跳转逻辑
    (event -src-> charger -LOCATED_IN-> station) 复刻一遍, 只为拿到 ID 对齐,
    保证第 i 行 embedding 对应的就是这里第 i 条记录的节点。
    """
    index_records: list[dict] = []
    for e_id, event in kg["Events"].items():
        # event -> charger
        rel_id = event["attributes"]["src_relation_ids"][0]
        charger_id = kg["Relations"][str(rel_id)]["target_id"]
        charger = kg["Entities"][str(charger_id)]

        # charger -LOCATED_IN-> station
        station_rel_id = None
        for idx in charger["attributes"]["src_relation_ids"]:
            rel = kg["Relations"][str(idx)]
            if rel["type"] == schema.RelationType.LOCATED_IN.name:
                station_rel_id = idx
                break
        station_id = kg["Relations"][str(station_rel_id)]["target_id"]

        index_records.append(
            {
                "event_int_id": int(e_id),
                "event_str_id": event["id"],
                "charger_int_id": int(charger_id),
                "charger_str_id": charger["id"],
                "station_int_id": int(station_id),
                "station_str_id": kg["Entities"][str(station_id)]["id"],
            }
        )
    return index_records


def main() -> None:
    parser = argparse.ArgumentParser(description="导出 KG 节点 embedding")
    parser.add_argument("--kg", default="grid_kg.json", help="知识图谱 JSON 路径")
    parser.add_argument("--ckpt", default="best_model.pt", help="训练好的模型权重")
    parser.add_argument("--out", default="embeddings", help="输出目录")
    parser.add_argument("--latent-dim", type=int, default=64, help="embedding 维度 (须与训练一致)")
    args = parser.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # ── 1. 加载 KG 并按训练时的方式构造、归一化特征 ──
    kg = DataHelper.load_kg_data(args.kg)
    data = DataHelper.prepare_data(kg)
    data = DataHelper.preprocess_data(data)
    index_records = collect_node_ids(kg)

    # ── 2. 还原模型结构, 灌入训练好的权重, 只用 encoder ──
    input_dims = {m: data[m].shape[1] for m in ACTIVE_MODALITIES}
    print(f"模态输入维度: {input_dims}")

    model = MultiModalAutoEncoder(input_dims, latent_dim=args.latent_dim).to(device)
    state_dict = torch.load(args.ckpt, map_location=device, weights_only=True)
    model.load_state_dict(state_dict)
    model.eval()
    print(f"已加载模型权重: {args.ckpt}")

    # ── 3. 逐模态跑 encoder, 得到 embedding ──
    embeddings: dict[str, np.ndarray] = {}
    with torch.no_grad():
        for modality in ACTIVE_MODALITIES:
            x = data[modality].to(device)
            z = model.ae_net[modality].encoder(x)  # 只取 encoder, 不用 decoder
            embeddings[modality] = z.cpu().numpy().astype(np.float32)
            print(f"  {modality:8s} embedding: {embeddings[modality].shape}")

    # ── 4. 落盘: 向量 .npy + ID 映射 .json + 元信息 ──
    for modality, vec in embeddings.items():
        np.save(out_dir / f"{modality}_embeddings.npy", vec)

    with (out_dir / "embedding_index.json").open("w", encoding="utf-8") as f:
        json.dump(index_records, f, ensure_ascii=False, indent=2)

    meta = {
        "num_records": len(index_records),
        "latent_dim": args.latent_dim,
        "modalities": ACTIVE_MODALITIES,
        "input_dims": input_dims,
        "source_kg": os.path.abspath(args.kg),
        "checkpoint": os.path.abspath(args.ckpt),
        "files": {m: f"{m}_embeddings.npy" for m in ACTIVE_MODALITIES},
        "note": "第 i 行向量对应 embedding_index.json 第 i 条记录的节点 ID",
    }
    with (out_dir / "meta.json").open("w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    print(f"\n✔ 导出完成, 共 {len(index_records)} 条记录, 输出目录: {out_dir.resolve()}")


if __name__ == "__main__":
    main()
