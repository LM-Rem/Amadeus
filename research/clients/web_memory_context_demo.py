"""Run the Web evidence example with disposable synthetic data. Accepts no account or path."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from uuid import uuid4

from amadeus.web_memory_context import read_local_context
from amadeus.web_private_pair import PrivatePair


def _op(**values):
    return {"op_id": str(uuid4()), **values}


def run():
    with TemporaryDirectory(prefix="amadeus-evidence-demo-") as temp:
        node = PrivatePair(Path(temp) / "synthetic.sqlite3", "cloud")
        try:
            new = _op(title="合成观测", date="2035-08-12")
            source = node.state("agenda", new)["agenda"][0]["id"]
            node.state("agenda", _op(id=source, title="合成观测", date="2035-08-19"))
            query = "合成观测原定哪一天，现在是哪一天？"
            result = read_local_context(node, query, agenda_ids=[source], allow_local=True, private=False)
            if tuple(e.scheduled_date for e in result.evidence) != ("2035-08-12", "2035-08-19"):
                raise RuntimeError("synthetic_dates_did_not_match")
            denied = read_local_context(node, query, agenda_ids=[source])
            node.state("delete", _op(id=source))
            deleted = read_local_context(node, query, agenda_ids=[source], allow_local=True, private=False)
            if denied.status != "local_only_off" or deleted.status != "no_evidence":
                raise RuntimeError("synthetic_boundary_did_not_hold")
            return {"仅合成示例": True, "来源角色": [e.kind for e in result.evidence],
                    "日程日期": [e.scheduled_date for e in result.evidence],
                    "默认": denied.status, "删除后": deleted.status}
        finally:
            node.stop()


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
