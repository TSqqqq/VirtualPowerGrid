from manager import schema
from abc import ABC, abstractmethod

class BaseEntity(ABC):   

    def __init__(self, e_id: str, e_type: str, src_relation_ids = None, tar_relation_ids = None, **kwargs):
        self.id = e_id
        self.type = e_type
        self.src_relation_ids = src_relation_ids if src_relation_ids is not None else []
        self.tar_relation_ids = tar_relation_ids if tar_relation_ids is not None else []
        for key, value in kwargs.items():
            setattr(self, key, value)
        # 验证，检查属性是否满足要求
        self.validate()

    @abstractmethod
    def validate(self):
        pass

    def to_dict(self):
        return {
            "id": self.id,
            "type": self.type,
            "attributes": {k: v for k, v in self.__dict__.items() if k not in ["id", "type"]}
        }
    
    @classmethod
    def from_dict(cls, data: dict):
        return cls(
            e_id = data.get("id"),
            e_type = data.get("type"),
            **data.get("attributes", {})
        )
    
class Relation:
    
    def __init__(self, r_id, r_type: schema.RelationType, source_id, target_id, **kwargs):
        self.id = r_id
        self.type = r_type.name
        self.source_id = source_id
        self.target_id = target_id

    def to_dict(self):
        return {
            "id": self.id,
            "type": self.type,
            "source_id": self.source_id,
            "target_id": self.target_id,
        }
    
    @classmethod
    def from_dict(cls, data: dict):
        return cls(
            r_id = data.get("id"),
            r_type = data.get("type"),
            source_id = data.get("source_id"),
            target_id = data.get("target_id")
        )
    

class Event(BaseEntity):

    def __init__(self, e_id, e_type: schema.EventType, **kwargs):
        super().__init__(e_id, e_type.name, **kwargs)

    def validate(self):
        pass


class State(BaseEntity):

    def __init__(self, e_id, e_type, timestamp, **kwargs):
        self.timestamp = timestamp
        super().__init__(e_id, e_type.name, **kwargs)

    def validate(self):
        pass


class Policy(BaseEntity):

    def __init__(self, e_id, e_type, rule_callback: list, src_relation_ids=None, tar_relation_ids=None, **kwargs):
        self.rule_callback = rule_callback
        super().__init__(e_id, e_type, src_relation_ids, tar_relation_ids, **kwargs)


    def rule_check(self):
        # 将文本库抽象成一些可执行的规则函数，在rule_callback中进行注册
        # 该函数通过依次遍历rule_callback函数列表，将这些函数应用到连接的对应的实体上进行检查，随后执行相应逻辑
        pass

    def validate(self):
        pass