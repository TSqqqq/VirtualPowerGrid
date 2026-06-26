import hashlib, json

class KGIDManager:

    def __init__(self):
        self.counters = {}
        self.str2int = {}
        self.int2str = {}
        self.next_int = 0

    # ===== 实体ID =====
    def gen_entity_id(self, prefix):
        self.counters.setdefault(prefix, 0)
        self.counters[prefix] += 1
        eid = f"{prefix}_{self.counters[prefix]}"

        self._register(eid)
        return eid

    # ===== 关系ID =====
    def gen_relation_id(self, source, target, rel_type):
        raw = f"{source}_{target}_{rel_type}"
        rid = hashlib.md5(raw.encode()).hexdigest()

        self._register(rid)
        return rid

    # ===== 内部int映射 =====
    def _register(self, str_id):
        if str_id not in self.str2int:
            self.str2int[str_id] = self.next_int
            self.int2str[self.next_int] = str_id
            self.next_int += 1

    def save_to_path(self, path):
        data = {
            "counters": self.counters,
            "str2int": self.str2int,
            "int2str": self.int2str,
            "next_int": self.next_int
        }
        with open(path, "w") as f:
            json.dump(data, f, indent=4)

    @classmethod
    def load_from_path(cls, path):
        with open(path, "r") as f:
            data = json.load(f)
        manager = cls()
        manager.counters = data["counters"]
        manager.str2int = data["str2int"]
        manager.int2str = {int(k): v for k, v in data["int2str"].items()}
        manager.next_int = data["next_int"]
        return manager

    def to_int(self, str_id):
        return self.str2int[str_id]

    def to_str(self, int_id):
        return self.int2str[int_id]