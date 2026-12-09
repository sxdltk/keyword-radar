"""批量分组算法的验证：复刻用户举的例子（nas / 部署sql+bitmanage / minimax）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import cluster  # noqa: E402


def kw(*words):
    return [{"word": w, "score": 0.9, "type": "term"} for w in words]


CASES = {
    "用户举例": [
        {"index": 0, "keywords": kw("nas", "群晖", "存储", "硬盘"),
         "text": "群晖 NAS 存储 硬盘 容量 共享文件夹"},
        {"index": 1, "keywords": kw("部署", "sql", "nas", "bitmanage"),
         "text": "有人在 NAS 上部署 sql 数据库 用 BitManage 管理"},
        {"index": 2, "keywords": kw("bitmanage", "备份", "管理"),
         "text": "BitManage 备份管理 任务列表"},
        {"index": 3, "keywords": kw("minimax", "api", "开放平台"),
         "text": "MiniMax 开放平台 API 文档"},
    ],
    "同一话题应合并": [
        {"index": 0, "keywords": kw("docker", "compose", "部署", "nginx"),
         "text": "docker compose 部署 nginx"},
        {"index": 1, "keywords": kw("docker", "compose", "报错", "nginx"),
         "text": "docker compose 启动报错 nginx"},
    ],
    "完全无关": [
        {"index": 0, "keywords": kw("minimax", "api"), "text": "MiniMax API"},
        {"index": 1, "keywords": kw("rust", "编译器"), "text": "rust 编译器"},
    ],
}


def main():
    ok = True
    for name, items in CASES.items():
        res = cluster.group(items)
        groups = res["groups"]
        rels = res["relations"]
        print("== %s ==" % name)
        for g in groups:
            print("   组%d: 成员%s · %s" % (g["index"], g["members"], g["title"]))
        for r in rels:
            print("   关联: 组%d <-> 组%d  %s" % (r["a"], r["b"], r["reason"]))
        if name == "用户举例":
            if len(groups) != 3:
                print("   !! 期望 3 组，实际 %d" % len(groups))
                ok = False
            members = sorted([sorted(g["members"]) for g in groups])
            if members != [[0], [1, 2], [3]]:
                print("   !! 分组不符合预期：%s" % members)
                ok = False
            if not any({r["a"], r["b"]} == {0, 1} for r in rels):
                print("   !! 缺少 nas 组与 部署sql 组之间的双向引用")
                ok = False
        if name == "同一话题应合并" and len(groups) != 1:
            print("   !! 期望合并成 1 组")
            ok = False
        if name == "完全无关" and (len(groups) != 2 or rels):
            print("   !! 不相关线索不该合并或关联")
            ok = False
    print("\n结果：", "全部通过" if ok else "存在失败用例")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
