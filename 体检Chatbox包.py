#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""体检Chatbox包.py —— 导入失败时，先告诉你是哪一条不满足

用法
    python3 体检Chatbox包.py 某人给的.zip

它逐条查 RikkaHub 导入器真正会 require 的东西（依据 ChatboxImporter.kt / BackupVM.kt）：

    ① zip 能不能打开
    ② 根目录有没有 manifest.json（**最常见的错：套了一层文件夹**）
    ③ manifest.format 必须 == "chatbox-backup"
    ④ manifest.formatVersion 必须 == 2
    ⑤ sessions[].path 在包里存在
    ⑥ 会话 JSON 有 messages 且非空
    ⑦ 每条消息 role ∈ {user, assistant}、contentParts 非空、timestamp 是整数毫秒

任何一条不过，导入就一定失败（或整条会话被静默跳过）。
全过还导不进去，那就不是格式问题，往「会话 id 已存在 → 跳过」「文件选择器拿不到文件」那边查。
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import zipfile

OK, BAD, WARN = "✅", "❌", "⚠️"


def check(path):
    try:
        size = os.path.getsize(path)
    except OSError as e:
        print("%s 找不到或读不了这个文件：%s（检查路径和文件权限）" % (BAD, e))
        return 1
    print("体检：%s（%.1f KB）\n" % (path, size / 1024))
    problems, warns = [], []

    try:
        z = zipfile.ZipFile(path)
    except Exception as e:
        print("%s 打不开，不是合法 zip：%s" % (BAD, e))
        return 1

    names = z.namelist()
    print("   条目 %d 个，前几个：%s" % (len(names), ", ".join(names[:4])))

    # ② manifest 位置
    if "manifest.json" not in names:
        nested = [n for n in names if n.endswith("/manifest.json")]
        if nested:
            print("%s manifest.json 在子目录里（%s）——**包里套了一层文件夹**" % (BAD, nested[0]))
            print("   修法：把里面那层的所有内容重新压到 zip 根目录，别带外层目录名。")
        else:
            print("%s 找不到 manifest.json —— 这根本不是 Chatbox 备份包" % BAD)
        return 2
    print("%s manifest.json 在根目录" % OK)

    try:
        m = json.loads(z.read("manifest.json").decode("utf-8"))
    except Exception as e:
        print("%s manifest.json 不是合法 JSON：%s" % (BAD, e))
        return 2
    if not isinstance(m, dict):
        print("%s manifest.json 顶层不是对象（应该是 {...}，不是数组或其他值）" % BAD)
        return 2

    # ③④ 格式与版本
    fmt, ver = m.get("format"), m.get("formatVersion")
    if fmt != "chatbox-backup":
        print("%s format = %r，应该是 \"chatbox-backup\"" % (BAD, fmt))
        problems.append("format")
    else:
        print("%s format 正确" % OK)
    if ver != 2:
        print("%s formatVersion = %r，应该是 2" % (BAD, ver))
        problems.append("formatVersion")
    else:
        print("%s formatVersion 正确" % OK)

    sessions = m.get("sessions")
    if not isinstance(sessions, list) or not sessions:
        print("%s sessions 不是非空数组 —— 没有会话可导" % BAD)
        problems.append("sessions")
        sessions = []
    else:
        print("   会话 %d 个" % len(sessions))

    # ⑤⑥⑦ 逐个会话
    for i, s in enumerate(sessions, 1):
        if not isinstance(s, dict):
            print("%s 会话%d 不是对象，读不了它的 path" % (BAD, i))
            problems.append("session")
            continue
        p = s.get("path")
        tag = "会话%d(%s)" % (i, s.get("id") or "无 id")
        if not isinstance(p, str) or not p or p not in names:
            print("%s %s：path %r 在包里不存在" % (BAD, tag, p))
            problems.append("path")
            continue
        try:
            sess = json.loads(z.read(p).decode("utf-8"))
        except Exception as e:
            print("%s %s：session.json 不是合法 JSON：%s" % (BAD, tag, e))
            problems.append("json")
            continue
        if not isinstance(sess, dict):
            print("%s %s：session.json 顶层不是对象" % (BAD, tag))
            problems.append("json")
            continue
        msgs = sess.get("messages")
        if not isinstance(msgs, list) or not msgs:
            print("%s %s：messages 不是非空数组（整条会被静默跳过）" % (BAD, tag))
            problems.append("empty")
            continue
        bad_role = bad_part = bad_ts = bad_shape = 0
        for mm in msgs:
            if not isinstance(mm, dict):
                bad_shape += 1
                continue
            if mm.get("role") not in ("user", "assistant"):
                bad_role += 1
            if not mm.get("contentParts"):
                bad_part += 1
            if not isinstance(mm.get("timestamp"), int):
                bad_ts += 1
        detail = []
        if bad_shape:
            detail.append("消息不是对象 %d 条" % bad_shape)
        if bad_role:
            detail.append("role 不认识 %d 条" % bad_role)
        if bad_part:
            detail.append("contentParts 为空 %d 条" % bad_part)
        if bad_ts:
            detail.append("timestamp 不是整数 %d 条" % bad_ts)
        if detail:
            print("%s %s：%d 条消息，但 %s" % (BAD, tag, len(msgs), "；".join(detail)))
            problems.append("message")
        else:
            print("%s %s：%d 条消息，结构合规" % (OK, tag, len(msgs)))
        meta = s.get("meta")
        if not isinstance(meta, dict) or not meta.get("name"):
            warns.append("会话%d 没有 meta.name（只是标题丢失，不影响导入）" % i)

    for w in warns:
        print("%s %s" % (WARN, w))

    print("\n—— 结论 ——")
    if problems:
        print("%s 格式不过：%s" % (BAD, "、".join(sorted(set(problems)))))
        print("   这几条里任何一条不过，RikkaHub 都导不进去。")
        return 3
    print("%s 格式全过。还导不进去就往这两处查：" % OK)
    print("   1) 同一个会话 id 以前导入过 → 会被跳过（不报错、也不新增）")
    print("   2) 文件选择器选不到该文件（先拷到 Download 再选）")
    return 0

def self_test():
    """离线自检：造一个合格包、一个套目录的包、一个格式不对的包，确认体检能分别识别。"""
    with tempfile.TemporaryDirectory() as td:
        def make(path, manifest, session=None, prefix=""):
            with zipfile.ZipFile(path, "w") as z:
                z.writestr(prefix + "manifest.json", json.dumps(manifest, ensure_ascii=False))
                if session is not None:
                    z.writestr(prefix + "sessions/ds_t/session.json", json.dumps(session, ensure_ascii=False))

        manifest = {"format": "chatbox-backup", "formatVersion": 2,
                    "sessions": [{"id": "ds_t", "path": "sessions/ds_t/session.json", "meta": {"name": "测试"}}]}
        session = {"id": "ds_t", "name": "测试",
                   "messages": [{"id": "1", "role": "user", "contentParts": [{"type": "text", "text": "hi"}], "timestamp": 1}]}

        ok = os.path.join(td, "ok.zip"); make(ok, manifest, session)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = check(ok)
        assert rc == 0, buf.getvalue()

        nested = os.path.join(td, "nested.zip"); make(nested, manifest, session, "folder/")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = check(nested)
        assert rc == 2 and "套了一层文件夹" in buf.getvalue(), buf.getvalue()

        bad = os.path.join(td, "bad.zip"); make(bad, {"format": "oops", "formatVersion": 2, "sessions": []})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = check(bad)
        assert rc == 3, buf.getvalue()

        non_obj = os.path.join(td, "manifest_list.zip"); make(non_obj, [])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = check(non_obj)
        assert rc == 2 and "顶层不是对象" in buf.getvalue(), buf.getvalue()

        bad_sess = os.path.join(td, "session_list.zip"); make(bad_sess, manifest, [])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = check(bad_sess)
        assert rc == 3 and "session.json 顶层不是对象" in buf.getvalue(), buf.getvalue()

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = check(os.path.join(td, "nope.zip"))
        assert rc == 1 and "找不到或读不了" in buf.getvalue(), buf.getvalue()

        bad_sessions = os.path.join(td, "sessions_str.zip")
        make(bad_sessions, {"format": "chatbox-backup", "formatVersion": 2, "sessions": "oops"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = check(bad_sessions)
        assert rc == 3 and "sessions 不是非空数组" in buf.getvalue(), buf.getvalue()
    print("✅ 体检脚本离线自检通过：7 组")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] in ("-h", "--help"):
        print("用法: python3 体检Chatbox包.py <某人的.zip> 或 --self-test")
        sys.exit(0)
    if len(sys.argv) >= 2 and sys.argv[1] == "--self-test":
        self_test()
        sys.exit(0)
    if len(sys.argv) < 2:
        sys.exit("用法: python3 体检Chatbox包.py <某人的.zip> 或 --self-test")
    sys.exit(check(sys.argv[1]))
