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

注意
    RikkaHub 导入前会查会话 id，已存在就整条跳过（不覆盖、也不重复）。
    同一个包导第二次 = 新增 0 条。想并存多份，一定要给 --tag。

一条链接 = 一个会话；多条链接打成一个包，一次导入。
"""
import argparse
import json
import os
import re
import sys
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


def fetch_biz(share_id, timeout=40):
    url = "%s?share_id=%s" % (API, share_id)
    req = urlreq.Request(url, headers=HEADERS)
    try:
        with urlreq.urlopen(req, timeout=timeout) as r:
            raw = json.loads(r.read().decode("utf-8"))
    except urlerr.HTTPError as e:
        raise RuntimeError("HTTP %s：%s" % (e.code, e.reason))
    except Exception as e:
        raise RuntimeError("抓取失败：%s" % e)
    if raw.get("code") != 0:
        raise RuntimeError("接口拒了：code=%s msg=%r" % (raw.get("code"), raw.get("msg")))
    return raw["data"]["biz_data"]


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
    stats = {"think": 0, "files": 0, "tip": 0, "other": 0, "empty": 0}
    raw = list(biz.get("messages") or [])
    raw.sort(key=lambda m: m.get("message_id") or 0)
    # 按 message_id 排完后顺手核对 parent 链：若分享里混进了分叉，别静默错序
    for prev, cur in zip(raw, raw[1:]):
        pid = cur.get("parent_id")
        if pid is not None and pid != prev.get("message_id"):
            print("⚠️ %s：parent 链不连续（id=%s 的 parent=%s，上一条 id=%s），可能含分叉；请核对导出的对话顺序"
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
                    first_text = p["text"].strip().splitlines()[0]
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
                break

    sid = "ds_%s%s" % (share_id, ("_" + tag) if tag else "")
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


def verify_zip(path, manifest):
    """只验 ChatboxImporter.kt 里真正会 require 的那几条；过不了就是白导。"""
    problems = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        m = json.loads(z.read("manifest.json").decode("utf-8"))
        if m.get("format") != "chatbox-backup":
            problems.append("format 不是 chatbox-backup")
        if m.get("formatVersion") != 2:
            problems.append("formatVersion 不是 2")
        if "manifest.json" not in names:
            problems.append("缺 manifest.json")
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
    args = ap.parse_args()

    attach_text = None
    if args.attach_dir:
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
    if args.from_json:
        d = json.load(open(args.from_json, encoding="utf-8"))
        biz = d["data"]["biz_data"] if "data" in d else d
        stem = os.path.splitext(os.path.basename(args.from_json))[0]
        share_id = re.sub(r"[^A-Za-z0-9_-]", "", (stem.split("_", 1)[1] if "_" in stem else stem)) or "local"
        sid, session, entry, stats = biz_to_session(biz, share_id, args.with_think, attach_text, args.tag)
        packets.append((sid, session, entry, stats))
        print("📦 %s：%d 条消息（思考链 %d 条%s · 附件 %d · 丢 TIP %d · 空 %d）"
              % (sid, len(session["messages"]), stats["think"], "已留" if args.with_think else "已丢", stats["files"], stats["tip"], stats["empty"]))
    else:
        if not args.links:
            ap.error("至少给一条分享链接，或用 --from-json")
        for link in args.links:
            try:
                share_id = parse_share_id(link)
                biz = fetch_biz(share_id)
            except Exception as e:
                print("❌ %s：%s" % (link, e))
                continue
            sid, session, entry, stats = biz_to_session(biz, share_id, args.with_think, attach_text, args.tag)
            packets.append((sid, session, entry, stats))
            print("📦 %s：%d 条消息（思考链 %d 条%s · 附件 %d · 丢 TIP %d · 空 %d）"
                  % (sid, len(session["messages"]), stats["think"], "已留" if args.with_think else "已丢", stats["files"], stats["tip"], stats["empty"]))

    if not packets:
        print("❌ 一个会话都没成功，不出包")
        return 1

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    manifest = write_zip(args.out, packets)
    problems, total = verify_zip(args.out, manifest)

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
    print("✅ 自检通过（format / formatVersion / 路径 / 角色 / 内容 / 时间戳 六项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
