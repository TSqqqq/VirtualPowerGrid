import json, copy
import src
from manager import schema, kg_id
from manager.schema import KG_TEMPLATE, RelationType
from src.proto_class import Relation
from src.entites import Region, GridNode, Station


def main():

    kg_data = copy.deepcopy(KG_TEMPLATE)
    
    # 设置关系类型
    kg_data["RelationType"] = [rt.name for rt in RelationType]

    id_gen = kg_id.KGIDManager()

    # 设置实体
    # TODO: 生成实体数据并添加到kg_data["Entities"]
    # 示例：创建Region实体
    city_list = ['Shanghai', 'Beijing', 'Guangzhou']
    country = 'CN'
    for city in city_list:
        s_idx = id_gen.gen_entity_id(prefix='Region')
        e = Region(e_id=s_idx, city=city, country=country)
        s2i = id_gen.to_int(s_idx)
        kg_data["Entities"][s2i] = e.to_dict()

    # 创建GridNode实体
    node_idx = id_gen.gen_entity_id(prefix='GridNode')
    grid_node = GridNode(e_id=node_idx, max_capacity_MW=10000, carbon_factor=0.5, voltage_level='Transmission')
    s2i = id_gen.to_int(node_idx)
    kg_data["Entities"][s2i] = grid_node.to_dict()

    # 创建node与region的关系
    region_idx_list = []
    for key, value in id_gen.int2str.items():
        if value.startswith('Region'):
            region_idx_list.append(key)
    for r_idx in region_idx_list:
        if kg_data["Entities"][r_idx]["attributes"]["city"] == 'Shanghai':
            rel_id = id_gen.gen_relation_id(source=node_idx, target=id_gen.to_str(r_idx), rel_type=schema.RelationType.LOCATED_IN.name)
            c_relation = Relation(
                r_id = rel_id,
                r_type = schema.RelationType.LOCATED_IN,
                source_id = id_gen.to_int(node_idx),
                target_id = r_idx,
            )
            kg_data["Relations"][id_gen.to_int(rel_id)] = c_relation.to_dict()
            kg_data['Entities'][r_idx]["attributes"]["tar_relation_ids"].append(id_gen.to_int(rel_id))
            kg_data['Entities'][id_gen.to_int(node_idx)]["attributes"]["src_relation_ids"].append(id_gen.to_int(rel_id))
            break


    # 创建Station实体
    type_list = [schema.ChargerLocationType.HIGHWAY, schema.ChargerLocationType.RESIDENTIAL, schema.ChargerLocationType.OFFICE, schema.ChargerLocationType.COMMERCIAL]
    for s_type in type_list:
        s_idx = id_gen.gen_entity_id(prefix='Station')
        station = Station(e_id=s_idx, location=s_type, num_port=50, available_ports=50, max_power_kW=1200)
        s2i = id_gen.to_int(s_idx)
        kg_data["Entities"][s2i] = station.to_dict()
        # 创建关系
        rel_id = id_gen.gen_relation_id(source=s_idx, target=node_idx, rel_type=schema.RelationType.LOCATED_IN.name)
        c_relation = Relation(
            r_id = rel_id,
            r_type = schema.RelationType.LOCATED_IN,
            source_id = s2i,
            target_id = id_gen.to_int(node_idx),
        )
        kg_data["Relations"][id_gen.to_int(rel_id)] = c_relation.to_dict()
        kg_data["Entities"][s2i]["attributes"]["src_relation_ids"].append(id_gen.to_int(rel_id))
        kg_data["Entities"][id_gen.to_int(node_idx)]["attributes"]["tar_relation_ids"].append(id_gen.to_int(rel_id))


    # 保存kg
    with open('grid_kg.json', 'w') as f:
        json.dump(kg_data, f, indent=4)

    id_gen.save_to_path('kg_id_stats.json')
    pass
    

if __name__ == "__main__":
    main()