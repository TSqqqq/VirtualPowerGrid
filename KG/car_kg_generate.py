import json
import os
import copy
from pathlib import Path

from manager.schema import KG_TEMPLATE, CarEntityType, CarRelationType, RelationType
from manager import kg_id
from src.proto_class import Relation
from src import entites


def main():
    print("开始融合车辆图谱...")

    # 1. 载入精炼后的车端图谱数据
    refined_json_path = r"D:\Users\11318\Desktop\虚拟电网项目\code\mydownload\kg_output\car_kg_refined.json"
    if not os.path.exists(refined_json_path):
        print(f"找不到文件: {refined_json_path}")
        return

    with open(refined_json_path, "r", encoding="utf-8") as f:
        car_data = json.load(f)

    nodes = car_data.get("nodes", [])
    edges = car_data.get("edges", [])

    print(f"读取到 {len(nodes)} 个节点, {len(edges)} 条边.")

    # 2. 初始化 KG 数据结构
    kg_data = copy.deepcopy(KG_TEMPLATE)

    # 填入关系类型（将车网关系和通用关系融合）
    kg_data["RelationType"] = [rt.name for rt in RelationType] + [crt.name for crt in CarRelationType]

    # 初始化 ID 生成器
    id_gen = kg_id.KGIDManager()

    # 缓存：旧hash_id -> 新 KG_id (str)
    id_mapping = {}

    # 类型映射表：将 JSON 中的中文类型，映射为我们刚写好的 Python 实体类
    type_class_map = {
        "车型": entites.VehicleModel,
        "厂商": entites.Manufacturer,
        "电池包": entites.BatteryPack,
        "充电能力": entites.ChargeCapacity,
        "连接器类型": entites.ConnectorType,
        "充电模式": entites.ChargeMode,
        "能耗与续航": entites.EnergyRange,
    }

    type_prefix_map = {
        "车型": "VehicleModel",
        "厂商": "Manufacturer",
        "电池包": "BatteryPack",
        "充电能力": "ChargeCapacity",
        "连接器类型": "ConnectorType",
        "充电模式": "ChargeMode",
        "能耗与续航": "EnergyRange",
    }

    # 3. 实例化并装载实体
    print("正在实例化车辆节点...")
    for node in nodes:
        node_id_old = node["id"]
        node_type = node["type"]
        properties = node.get("properties", {})

        # 兼容加入 default name
        if "name" not in properties and "name" in node:
            properties["name"] = node["name"]

        if node_type in type_class_map:
            TargetClass = type_class_map[node_type]
            prefix = type_prefix_map.get(node_type, "CarNode")

            # 申请新 ID
            new_str_id = id_gen.gen_entity_id(prefix=prefix)
            id_mapping[node_id_old] = new_str_id

            # 实例化
            entity = TargetClass(e_id=new_str_id, **properties)

            # 转整型 ID 并存入
            new_int_id = id_gen.to_int(new_str_id)
            kg_data["Entities"][new_int_id] = entity.to_dict()

    # 4. 实例化并装载关系
    print("正在实例化车辆关系边...")
    edge_type_map = {"具有": CarRelationType.HAS_ATTRIBUTE, "兼容": CarRelationType.COMPATIBLE_WITH}

    for edge in edges:
        source_old = edge["source"]
        target_old = edge["target"]
        edge_type_cn = edge["type"]

        if source_old not in id_mapping or target_old not in id_mapping:
            continue

        source_new = id_mapping[source_old]
        target_new = id_mapping[target_old]

        if edge_type_cn in edge_type_map:
            mapped_type = edge_type_map[edge_type_cn]

            # 这里 mapped_type.name 是类似于 HAS_ATTRIBUTE 的字符串
            rel_id = id_gen.gen_relation_id(source=source_new, target=target_new, rel_type=mapped_type.name)

            c_relation = Relation(
                r_id=rel_id,
                r_type=mapped_type,
                source_id=id_gen.to_int(source_new),
                target_id=id_gen.to_int(target_new),
            )

            kg_data["Relations"][id_gen.to_int(rel_id)] = c_relation.to_dict()

            # 更新双向邻接表
            kg_data["Entities"][id_gen.to_int(target_new)]["attributes"].setdefault("tar_relation_ids", []).append(
                id_gen.to_int(rel_id)
            )
            kg_data["Entities"][id_gen.to_int(source_new)]["attributes"].setdefault("src_relation_ids", []).append(
                id_gen.to_int(rel_id)
            )

    # 5. 保存独立车辆图谱与ID记录
    out_path = Path("car_grid_kg.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(kg_data, f, indent=4, ensure_ascii=False)

    id_gen.save_to_path("car_kg_id_stats.json")

    print(f"图谱生成完成! 实体数量: {len(kg_data['Entities'])}, 关系数量: {len(kg_data['Relations'])}")
    print(f"已输出至: {out_path.absolute()}")


if __name__ == "__main__":
    main()
