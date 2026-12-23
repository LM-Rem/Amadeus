"""QQ personal sticker catalog CLI. Run from the Amadeus code root with -m."""
import argparse
import json
from pathlib import Path

from amadeus.qq_catalog_admin import CatalogError, operate, prepare


def main(argv=None):
    p = argparse.ArgumentParser(description="只维护本机 QQ 表情包。不启动服务、不外传、不更改发送授权。")
    p.add_argument("--state", type=Path, help="QQ 私有状态目录的绝对路径")
    p.add_argument("--credentials", type=Path, help="既有 QQ 私有配置目录；不读取 AppSecret")
    sub = p.add_subparsers(dest="action", required=True)
    prep = sub.add_parser("prepare", help="无需配置：先在个人电脑生成去元数据的 PNG，只新建、不上传")
    prep.add_argument("source", type=Path, metavar="FILE")
    prep.add_argument("destination", type=Path, metavar="NEW.png")
    sub.add_parser("list", help="列出 ID、本机说明和已有表情映射")
    add = sub.add_parser("add", help="添加一份明确指定的本机静态 PNG/JPEG；只保留像素")
    add.add_argument("sid", metavar="ID")
    add.add_argument("source", type=Path, metavar="FILE")
    add.add_argument("--label", default="", help="仅机主可见的简短标签/描述，不进入模型")
    describe = sub.add_parser("describe", help="修改本机标签（空字符串清空）")
    describe.add_argument("sid", metavar="ID")
    describe.add_argument("label", metavar="LABEL")
    m = sub.add_parser("map", help="设定一个表情到素材 ID 的传统映射；不会开启自动媒体")
    m.add_argument("face", metavar="FACE")
    m.add_argument("sid", metavar="ID")
    sub.add_parser("unmap", help="撤销一个传统映射，不删除素材").add_argument("face", metavar="FACE")
    sub.add_parser("remove", help="撤回 ID，删除单独保存的副本和关联映射，不动原图").add_argument("sid", metavar="ID")
    a = vars(p.parse_args(argv))
    state, creds, action = a.pop("state"), a.pop("credentials"), a.pop("action")
    try:
        if action == "prepare":
            result = prepare(**a)
        elif state is None or creds is None:
            p.error("此命令需要 --state 和 --credentials")
        else:
            result = operate(state, creds, action, **a)
    except (ValueError, OSError, TypeError, RuntimeError) as e:
        p.exit(2, (str(e) if isinstance(e, CatalogError) else "catalog_or_config_unavailable") + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
