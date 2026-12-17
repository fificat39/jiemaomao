#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""转Chatbox包.py —— DeepSeek 分享链接 → Chatbox 备份包（RikkaHub 可直接导入）

为什么绕这一圈：RikkaHub 不认 DeepSeek 的导出格式，但它自带 ChatboxImporter（认 chatbox-backup v2）。
把分享对话转成 Chatbox 的包，用 RikkaHub 现成的导入功能吃进去，不碰它的数据库。

用法
    python3 转Chatbox包.py <链接或 share_id> [更多链接...] -o 输出.zip
    python3 转Chatbox包.py --from-json 接猫_xxx.json -o 输出.zip   # 用已抓好的包，不联网
    python3 转Chatbox包.py <链接> --no-think                      # 不要思考链（省 token 用）
    python3 转Chatbox包.py <链接> --tag 副本2                     # 同一个对话要第二份：必须换 id
    python3 转Chatbox包.py --self-test                              # 离线自检（不联网）

注意
    RikkaHub 导入前会查会话 id，已存在就整条跳过（不覆盖、也不重复）。
    同一个包导第二次 = 新增 0 条。想并存多份，一定要给 --tag。

一条链接 = 一个会话；多条链接打成一个包，一次导入。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import zipfile
from urllib import error as urlerr
from urllib import request as urlreq

API = "https://chat.deepseek.com/api/v0/share/content"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"),
    "Accept": "*/*",
    "Referer": "https://chat.deepseek.com/",
    "Origin": "https://chat.deepseek.com",
}
ROLE_MAP = {"USER": "user", "ASSISTANT": "assistant"}
LABEL_SKIP = {"TIP"}          # 「本回答由 AI 生成」这类模板字，不是对话内容


# ---------- 抓 ----------

def parse_share_id(s):
    s = (s or "").strip()
    m = re.search(r"/share/([A-Za-z0-9_-]+)", s)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{6,120}", s):
        return s
    raise ValueError("看不懂的分享标识：%r" % s)


def extract_biz(raw):
    """检查接口返回的 JSON；不合法时给出人话原因，而不是让上层崩在 None 上。"""
    if not isinstance(raw, dict):
        raise RuntimeError("接口返回的不是 JSON 对象：可能被网络拦截了，或官方改了接口")
    if raw.get("code") != 0:
        raise RuntimeError("接口拒了：code=%s msg=%r（分享链接可能无效，或接口规则变了）" % (raw.get("code"), raw.get("msg")))
    data = raw.get("data")
    if not isinstance(data, dict):
        raise RuntimeError("接口返回里没有 data：官方可能改了接口，或分享链接已失效")
    biz_code = data.get("biz_code", 0)
    if biz_code not in (0, None):
        raise RuntimeError("这个分享链接打不开了：biz_code=%s（分享可能已过期、被删除、未公开，或链接不完整）" % biz_code)
    biz = data.get("biz_data")
    return validate_biz(biz)


def validate_biz(biz):
    """两种输入（接口原包 / 直接 biz_data）都走这一套消息结构检查。"""
    if not isinstance(biz, dict):
        raise RuntimeError("这个分享里没有对话内容：分享可能已过期/被删除，或官方改了接口")
    msgs = biz.get("messages")
    if not isinstance(msgs, list) or not msgs:
        raise RuntimeError("这个分享里没有消息：可能没有勾选任何对话，或分享已失效")
    for i, m in enumerate(msgs, 1):
        if not isinstance(m, dict) or m.get("message_id") is None:
            raise RuntimeError("分享第 %d 条消息格式不对：官方可能改了接口" % i)
        frags = m.get("fragments")
        if frags is not None and not isinstance(frags, list):
            raise RuntimeError("分享第 %d 条消息的片段格式不对：官方可能改了接口" % i)
        for frag in frags or []:
            if not isinstance(frag, dict):
                raise RuntimeError("分享第 %d 条消息的片段格式不对：官方可能改了接口" % i)
    return biz


def fetch_biz(share_id, timeout=40):
    url = "%s?share_id=%s" % (API, share_id)
    req = urlreq.Request(url, headers=HEADERS)
    try:
        with urlreq.urlopen(req, timeout=timeout) as r:
            raw = json.loads(r.read().decode("utf-8"))
    except urlerr.HTTPError as e:
        raise RuntimeError("HTTP %s：%s（可能是网络或接口暂时不可用）" % (e.code, e.reason))
    except ValueError:
        raise RuntimeError("接口返回的不是合法 JSON，可能被网络拦截了，或官方改了接口")
    except Exception as e:
        raise RuntimeError("抓取失败：%s（检查网络后再试一次）" % e)
    return extract_biz(raw)


def share_id_from_json_path(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    if stem.startswith("接猫_"):
        stem = stem[3:]
    sid = re.sub(r"[^A-Za-z0-9_-]", "", stem)
    if not sid:
        sid = "local_" + hashlib.md5(os.path.basename(path).encode("utf-8")).hexdigest()[:8]
    return sid


def load_biz_from_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        raise RuntimeError("找不到文件：%s（检查路径是否正确）" % path)
    except (OSError, ValueError) as e:
        raise RuntimeError("读取 JSON 失败：%s（文件读不了，或不是合法 JSON）" % e)
    if isinstance(d, dict) and "data" in d:
        return extract_biz(d)
    if isinstance(d, dict) and "messages" in d:
        if not isinstance(d.get("messages"), list) or not d["messages"]:
            raise RuntimeError("这个 JSON 既不是接口原始返回，也不像 biz_data：缺少 messages 或为空；请确认用的是接猫导出的文件")
        return validate_biz(d)
    raise RuntimeError("这个 JSON 既不是接口原始返回，也不像 biz_data：缺少 messages 或为空；请确认用的是接猫导出的文件")


# ---------- 转 ----------

def fragments_to_parts(msg, stats, with_think=False):
    """一条 DeepSeek 消息 → Chatbox 的 contentParts 列表。顺序照原样，思考在前、正文在后。"""
    parts = []
    for frag in msg.get("fragments") or []:
        ftype = frag.get("type")
        text = frag.get("content") or ""
        if ftype in ("REQUEST", "RESPONSE"):
            if text.strip():
                parts.append({"type": "text", "text": text})
        elif ftype == "THINK":
            if text.strip():
                if with_think:
                    parts.append({"type": "reasoning", "text": text})
                stats["think"] += 1
        elif ftype == "FILE":
            names = [f.get("file_name") for f in (frag.get("files") or []) if f.get("file_name")]
            if names:
                parts.append({"type": "text", "text": "［附件：%s］" % "、".join(names)})
                stats["files"] += len(names)
        elif ftype in LABEL_SKIP:
            stats["tip"] += 1
        elif text.strip():
            parts.append({"type": "text", "text": text})
            stats["other"] += 1
    return parts


def biz_to_session(biz, share_id, with_think=True, attach_text=None, tag=None):
    """biz_data → (session_id, session_json, manifest_entry, stats)"""
    stats = {"think": 0, "files": 0, "tip": 0, "other": 0, "empty": 0, "attach": 0, "chain": 0}
    raw = list(biz.get("messages") or [])
    raw.sort(key=lambda m: m.get("message_id") or 0)
    # 按 message_id 排完后顺手核对 parent 链：若分享里混进了分叉，别静默错序
    for prev, cur in zip(raw, raw[1:]):
        pid = cur.get("parent_id")
        if pid is not None and pid != prev.get("message_id"):
            stats["chain"] = 1
            print("⚠️ %s：parent 链不连续（id=%s 的 parent=%s，上一条 id=%s），可能含分叉，顺序可能不对"
                  % (share_id, cur.get("message_id"), pid, prev.get("message_id")))
            break

    messages = []
    prev_ms = 0
    first_text = None
    for m in raw:
        role = ROLE_MAP.get(m.get("role"))
        if not role:
            continue
        parts = fragments_to_parts(m, stats, with_think=with_think)
        if not parts:
            stats["empty"] += 1
            continue
        ms = int(round(float(m.get("inserted_at") or 0) * 1000))
        if ms <= prev_ms:            # DeepSeek 的 assistant 时间戳偶尔比 user 早 5ms
            ms = prev_ms + 1
        prev_ms = ms
        for p in parts:
            if p["type"] == "reasoning":
                p["startTime"] = ms
                p["duration"] = 0
        if first_text is None and role == "user":
            for p in parts:
                # 跳过附件占位行，标题要用真正的第一句话
                if p["type"] == "text" and not p["text"].startswith("［附件："):
                    first_line = next((ln.strip() for ln in p["text"].splitlines() if ln.strip()), "")
                    if first_line:
                        first_text = first_line
                        break
        messages.append({
            "id": str(m.get("message_id")),
            "role": role,
            "timestamp": ms,
            "contentParts": parts,
        })

    if attach_text and messages:
        for m in messages:                      # 挂到第一条用户消息尾巴上，位置最靠前
            if m["role"] == "user":
                m["contentParts"].append({"type": "text", "text": attach_text})
                stats["attach"] = 1
                break

    tag_id = ""
    if tag:
        tag_id = re.sub(r"[^A-Za-z0-9_-]", "", tag) or hashlib.md5(tag.encode("utf-8")).hexdigest()[:8]
    sid = "ds_%s%s" % (share_id, ("_" + tag_id) if tag_id else "")
    title = (first_text or "").strip()
    title = re.sub(r"\s+", " ", title)[:24] or ("DeepSeek 对话 %s" % share_id)
    if tag:
        title = "%s·%s" % (title, tag)
    created = messages[0]["timestamp"] if messages else 0
    session = {
        "id": sid,
        "name": title,
        "threadName": title,
        "starred": False,
        "settings": {},
        "messages": messages,
    }
    entry = {"id": sid, "path": "sessions/%s/session.json" % sid,
             "meta": {"name": title, "createdAt": created, "starred": False}}
    return sid, session, entry, stats


# ---------- 打包 ----------

def write_zip(target, packets):
    manifest = {"format": "chatbox-backup", "formatVersion": 2,
                "sessions": [e for _, _, e, _ in packets], "resources": []}
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        for sid, session, entry, _ in packets:
            z.writestr(entry["path"], json.dumps(session, ensure_ascii=False))
    return manifest


def verify_zip(path, manifest=None):
    """只验 ChatboxImporter.kt 里真正会 require 的那几条；过不了就是白导。"""
    problems = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "manifest.json" not in names:
            return ["缺 manifest.json"], 0
        m = json.loads(z.read("manifest.json").decode("utf-8"))
        if m.get("format") != "chatbox-backup":
            problems.append("format 不是 chatbox-backup")
        if m.get("formatVersion") != 2:
            problems.append("formatVersion 不是 2")
        total_msgs = 0
        for e in m.get("sessions", []):
            p = e.get("path")
            if p not in names:
                problems.append("%s 在包里找不到" % p)
                continue
            s = json.loads(z.read(p).decode("utf-8"))
            msgs = s.get("messages") or []
            total_msgs += len(msgs)
            if not msgs:
                problems.append("%s 一条消息都没有" % p)
            for msg in msgs:
                if msg.get("role") not in ("user", "assistant"):
                    problems.append("角色不认识：%r" % msg.get("role"))
                    break
                if not msg.get("contentParts"):
                    problems.append("消息 %r 没有内容" % msg.get("id"))
                    break
                if not isinstance(msg.get("timestamp"), int):
                    problems.append("消息 %r 时间戳不是整数毫秒" % msg.get("id"))
                    break
    return problems, total_msgs


def self_test():
    """离线自检：不联网、不读写仓库文件，只用合成的对话跑通转换和出包检查。"""
    n = 0
    assert parse_share_id("https://chat.deepseek.com/share/abc_def") == "abc_def"; n += 1
    biz = {"title": "测试", "messages": [
        {"message_id": 1, "parent_id": None, "role": "USER", "inserted_at": 1000,
         "fragments": [{"type": "REQUEST", "content": "第一句就是标题\n第二行"}]},
        {"message_id": 2, "parent_id": 1, "role": "ASSISTANT", "inserted_at": 1000.004,
         "fragments": [{"type": "THINK", "content": "想一下"}, {"type": "RESPONSE", "content": "答复"}]},
        {"message_id": 3, "parent_id": 2, "role": "USER", "inserted_at": 1001,
         "fragments": [{"type": "FILE", "files": [{"file_name": "图片.png"}]}]},
    ]}
    sid, session, entry, stats = biz_to_session(biz, "abc_def", with_think=True)
    assert sid == "ds_abc_def"; n += 1
    assert len(session["messages"]) == 3; n += 1
    assert session["threadName"] == "第一句就是标题"; n += 1
    assert session["messages"][1]["contentParts"][0]["type"] == "reasoning"; n += 1
    assert session["messages"][1]["timestamp"] > session["messages"][0]["timestamp"]; n += 1
    assert any("［附件：图片.png］" in p.get("text", "") for m in session["messages"] for p in m["contentParts"]); n += 1
    sid2, session2, _, _ = biz_to_session(biz, "abc_def", with_think=False, tag="copy2")
    assert sid2 == "ds_abc_def_copy2"; n += 1
    assert session2["threadName"].endswith("·copy2"); n += 1
    assert all(p.get("type") != "reasoning" for m in session2["messages"] for p in m["contentParts"]); n += 1
    # 第一条只有附件时，标题应跳到后面有文字的消息
    att_only = {"messages": [
        {"message_id": 1, "parent_id": None, "role": "USER", "inserted_at": 1,
         "fragments": [{"type": "FILE", "files": [{"file_name": "a.pdf"}]}]},
        {"message_id": 2, "parent_id": 1, "role": "USER", "inserted_at": 2,
         "fragments": [{"type": "REQUEST", "content": "后面的标题"}]},
    ]}
    _, s_att, _, _ = biz_to_session(att_only, "abc")
    assert s_att["threadName"] == "后面的标题"; n += 1
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "test.zip")
        manifest = write_zip(out, [(sid, session, entry, stats)])
        problems, total = verify_zip(out, manifest)
        assert not problems and total == 3; n += 2
    for payload, expect in [
        ({"code": 0, "data": {"biz_code": 0, "biz_data": None}}, "没有对话内容"),
        ({"code": 0, "data": {"biz_code": 1001, "biz_data": None}}, "biz_code=1001"),
        ({"code": 0, "data": {"biz_code": 0, "biz_data": {"messages": []}}}, "没有消息"),
    ]:
        try:
            extract_biz(payload)
            raise AssertionError("应该报错却没有报")
        except RuntimeError as e:
            assert expect in str(e), str(e)
            n += 1
    assert share_id_from_json_path("接猫_abc_def.json") == "abc_def"; n += 1
    assert share_id_from_json_path("abc_def.json") == "abc_def"; n += 1
    with tempfile.TemporaryDirectory() as td:
        bad_json = os.path.join(td, "bad.json")
        with open(bad_json, "w", encoding="utf-8") as f:
            f.write("not json")
        try:
            load_biz_from_json(bad_json)
            raise AssertionError("应该报错却没有报")
        except RuntimeError as e:
            assert "读取 JSON 失败" in str(e), str(e); n += 1
        null_biz = os.path.join(td, "null.json")
        with open(null_biz, "w", encoding="utf-8") as f:
            json.dump({"code": 0, "data": {"biz_code": 0, "biz_data": None}}, f)
        try:
            load_biz_from_json(null_biz)
            raise AssertionError("应该报错却没有报")
        except RuntimeError as e:
            assert "没有对话内容" in str(e), str(e); n += 1
        empty_biz = os.path.join(td, "empty.json")
        with open(empty_biz, "w", encoding="utf-8") as f:
            json.dump({"messages": []}, f)
        try:
            load_biz_from_json(empty_biz)
            raise AssertionError("应该报错却没有报")
        except RuntimeError as e:
            assert "缺少 messages 或为空" in str(e), str(e); n += 1
        no_manifest = os.path.join(td, "nomani.zip")
        with zipfile.ZipFile(no_manifest, "w") as z:
            z.writestr("x.txt", "x")
        problems, total = verify_zip(no_manifest)
        assert problems == ["缺 manifest.json"] and total == 0; n += 2
    print("✅ 离线自检通过：%d 项" % n)


# ---------- 主 ----------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("links", nargs="*", help="分享链接或 share_id，可给多个")
    ap.add_argument("-o", "--out", default="deepseek_导入.zip")
    ap.add_argument("--from-json", help="用已抓好的接猫 JSON，不联网（只支持单个会话）")
    ap.add_argument("--no-think", dest="with_think", action="store_false",
                    help="不要思考链（默认保留；去掉可省续聊的 input token）")
    ap.add_argument("--attach-dir", help="附件转录目录（*.md），把正文并进第一条用户消息")
    ap.add_argument("--tag", help="给会话 id/标题加后缀。RikkaHub 导入时会跳过同 id 的会话，想要多份并存就得换 id")
    ap.add_argument("--force", action="store_true", help="允许覆盖已存在的输出文件")
    ap.add_argument("--self-test", action="store_true", help="离线自检（不联网）")
    args = ap.parse_args()
    if args.self_test:
        self_test()
        return 0
    if args.from_json and args.links:
        ap.error("--from-json 和分享链接不能同时给，选一种就行")
    if args.tag and (not re.fullmatch(r"[A-Za-z0-9_\-\u4e00-\u9fff]{1,20}", args.tag) or ".." in args.tag):
        ap.error("--tag 只能用 1~20 个中文、字母、数字、下划线或短横线")
    if args.attach_dir and len(args.links) > 1:
        ap.error("--attach-dir 一次只能配一个会话；多条链接会把同一批附件正文加到每个会话里")
    if os.path.exists(args.out) and not args.force:
        ap.error("输出文件已存在：%s；换个 -o 名字，或加 --force 覆盖" % args.out)

    attach_text = None
    if args.attach_dir:
        if not os.path.isdir(args.attach_dir):
            ap.error("--attach-dir 目录不存在：%s" % args.attach_dir)
        import glob
        blobs = []
        for md in sorted(glob.glob(os.path.join(args.attach_dir, "*.md"))):
            body = open(md, encoding="utf-8").read()
            body = re.sub(r"^<!--.*?-->\s*", "", body, flags=re.S)   # 去掉生成标记
            blobs.append("### %s\n\n%s" % (os.path.splitext(os.path.basename(md))[0], body.strip()))
        if blobs:
            attach_text = ("\n\n---\n\n【附件原文】以下是当年那批附件的正文，"
                           "由服务端版面解析后转录，数学公式为 LaTeX。\n\n" + "\n\n".join(blobs))
            print("📎 附件正文并入：%d 份，共 %d 字" % (len(blobs), len(attach_text)))

    packets = []
    seen_sids = set()
    failed = 0
    if args.from_json:
        try:
            biz = load_biz_from_json(args.from_json)
            share_id = share_id_from_json_path(args.from_json)
            sid, session, entry, stats = biz_to_session(biz, share_id, args.with_think, attach_text, args.tag)
            if not session["messages"]:
                raise RuntimeError("没有可导出的消息（全是空内容或未知角色）")
        except Exception as e:
            print("❌ %s：%s" % (args.from_json, e))
            return 1
        packets.append((sid, session, entry, stats))
        seen_sids.add(sid)
        if attach_text and not stats.get("attach"):
            print("⚠️ 附件正文没挂上：这个会话没有可用的用户消息")
        print("📦 %s：%d 条消息（思考链 %d 条%s · 附件 %d · 忽略系统提示 %d · 空 %d）"
              % (sid, len(session["messages"]), stats["think"], "已留" if args.with_think else "已丢", stats["files"], stats["tip"], stats["empty"]))
    else:
        if not args.links:
            ap.error("至少给一条分享链接，或用 --from-json")
        for link in args.links:
            try:
                share_id = parse_share_id(link)
                biz = fetch_biz(share_id)
                sid, session, entry, stats = biz_to_session(biz, share_id, args.with_think, attach_text, args.tag)
                if not session["messages"]:
                    raise RuntimeError("没有可导出的消息（全是空内容或未知角色）")
                if sid in seen_sids:
                    raise RuntimeError("会话 id 重复（%s）：同一链接可能给了两次；删掉重复链接，或用 --tag 区分" % sid)
            except Exception as e:
                print("❌ %s：%s" % (link, e))
                failed += 1
                continue
            seen_sids.add(sid)
            packets.append((sid, session, entry, stats))
            if attach_text and not stats.get("attach"):
                print("⚠️ 附件正文没挂上：这个会话没有可用的用户消息")
            print("📦 %s：%d 条消息（思考链 %d 条%s · 附件 %d · 忽略系统提示 %d · 空 %d）"
                  % (sid, len(session["messages"]), stats["think"], "已留" if args.with_think else "已丢", stats["files"], stats["tip"], stats["empty"]))

    if not packets:
        print("❌ 一个会话都没成功，不出包")
        return 1

    try:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        manifest = write_zip(args.out, packets)
    except OSError as e:
        print("❌ 写不进输出文件：%s（检查路径是否存在、有没有写入权限、磁盘是否还有空间）" % e)
        return 1
    try:
        problems, total = verify_zip(args.out, manifest)
    except Exception as e:
        print("❌ 生成的包校验失败：%s；可能没写完或磁盘满了，请重试" % e)
        return 2

    print("=" * 46)
    print("📁 %s（%d B）" % (args.out, os.path.getsize(args.out)))
    if not args.tag:
        print("   提醒：这份会话 id 是 ds_<share_id>。同 id 已导入过的话会被跳过——")
        print("         要多一份请加 --tag 副本2，换掉 id 再导。")
    print("   会话 %d 个 ｜ 消息 %d 条" % (len(manifest["sessions"]), total))
    if problems:
        print("❌ 自检没过：")
        for p in problems[:10]:
            print("   ·", p)
        return 2
    chain_warned = any(s.get("chain") for _, _, _, s in packets)
    if failed:
        print("⚠️ 有 %d 条链接失败；包已生成，但只包含成功的那 %d 个会话" % (failed, len(packets)))
    if chain_warned:
        print("⚠️ 有会话的 parent 链不连续，对话顺序可能不对；建议回 DeepSeek 重新勾选后再生成链接，不要直接导入")
    print("✅ 自检通过（format / formatVersion / 路径 / 角色 / 内容 / 时间戳 六项）")
    return 1 if (failed or chain_warned) else 0


if __name__ == "__main__":
    sys.exit(main())
