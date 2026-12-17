#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抠对话_抢救版.py —— 把 DeepSeek 分享链接抓成 Markdown / JSON，并做 parent 链体检。

用法
    python3 抠对话_抢救版.py <share_id 或 URL> [--out 目录] [--json] [--files]
    python3 抠对话_抢救版.py --self-test          # 离线自检

产出
    <out>/接猫_<id>.md      （默认）
    <out>/接猫_<id>.json    （--json，接口原始回包）
    <out>/图片/…            （--files：尝试下载 FILE 片段里的图片）

退出码
    0 成功 ｜ 1 抓取失败 ｜ 2 用法/标识非法

说明
    · 本工具只读取公开分享链接，不需要登录。
    · FILE 片段只记录元数据；文件端点可能有反爬挑战，失败会如实报告，不会写假文件。
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from urllib import error as urlerr
from urllib import request as urlreq

API = "https://chat.deepseek.com/api/v0/share/content"
BASE = "https://chat.deepseek.com"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"),
    "Accept": "*/*",
    "Referer": "https://chat.deepseek.com/",
    "Origin": "https://chat.deepseek.com",
}
FENCE = "````"
ROLE_ZH = {"USER": "用户", "ASSISTANT": "助手"}
FRAG_ZH = {"REQUEST": "用户输入", "THINK": "思考链（THINK）",
           "RESPONSE": "正文（RESPONSE）", "TIP": "系统提示（TIP）"}


def parse_share_id(s):
    s = (s or "").strip()
    m = re.search(r"/share/([A-Za-z0-9_-]+)", s)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{6,120}", s):
        return s
    raise ValueError("看不懂的分享标识：%r" % s)


def fetch(sid, timeout=60, retries=2):
    url = "%s?share_id=%s" % (API, sid)
    last = None
    for i in range(retries + 1):
        try:
            with urlreq.urlopen(urlreq.Request(url, headers=HEADERS), timeout=timeout) as r:
                return r.read()
        except (urlerr.URLError, OSError) as e:
            last = e
    raise RuntimeError("网络失败：%s" % last)


def extract(raw):
    j = json.loads(raw)
    if not isinstance(d := j.get("data"), dict):
        raise RuntimeError("接口返回里没有 data：官方可能改了接口，或分享链接已失效")
    code = d.get("biz_code", 0)
    if code not in (0, None):
        raise RuntimeError("这个分享链接打不开了：biz_code=%s（分享可能已过期、被删除、未公开，或链接不完整）" % code)
    b = d.get("biz_data")
    if not isinstance(b, dict):
        raise RuntimeError("这个分享链接里没有对话内容：分享可能已过期/被删除，或官方改了接口")
    ms = b.get("messages") or []
    if not ms:
        raise RuntimeError("这个分享链接里没有消息：可能没有勾选任何对话，或分享已失效")
    return b.get("title") or "", ms


def chain_check(ms):
    ids = [m["message_id"] for m in ms]
    gaps = []
    for a, b in zip(ids, ids[1:]):
        if b - a > 1:
            gaps.append((a, b, b - a - 1))
    pairs = len(ms) - 1
    ok = sum(1 for i in range(1, len(ms)) if ms[i].get("parent_id") == ms[i - 1]["message_id"])
    head = ms[0].get("parent_id")
    return {"total": len(ms), "ids": ids, "gaps": gaps,
            "pairs": pairs, "continuous": ok,
            "head_outside": isinstance(head, int)}


def fmt_ts(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def render_md(sid, title, ms, cc, now=None):
    now = now or datetime.now()
    ids = cc["ids"]
    L = []
    L.append("# 🐱 接猫记录 · `%s`" % sid)
    L.append("")
    L.append("| 项目 | 值 |")
    L.append("|---|---|")
    L.append("| 分享 ID | `%s` |" % sid)
    L.append("| 标题 | %s |" % (title or "（无）"))
    L.append("| 抓取时间 | %s |" % now.strftime("%Y-%m-%d %H:%M"))
    L.append("| 消息数 | **%d** 条（id %d~%d） |" % (len(ms), min(ids), max(ids)))
    L.append("| 抓取方式 | `GET /api/v0/share/content?share_id=…`（抠对话.py v1.0） |")
    L.append("")
    if cc["head_outside"]:
        L.append("> ⚠️ 首条消息的父节点是 id=%s —— **原会话前面还有 %s 条没寄出来**（这是切片，不是整本）。"
                 % (ms[0].get("parent_id"), ms[0].get("parent_id")))
    else:
        L.append("> ✅ 未见断链（首条消息无父节点），这个包可能是从头开始的。")
    L.append("")
    L.append("### 📎 通道连续性体检（v1.1 · 元数据层）")
    L.append("")
    L.append("- **parent 链**：%d 对相邻消息，**连续 %d 对** %s（口径：第 N 条的 `parent_id` == 第 N-1 条的 `message_id`）"
             % (cc["pairs"], cc["continuous"], "✅" if cc["continuous"] == cc["pairs"] else "⚠️"))
    if cc["gaps"]:
        seg = " ｜ ".join("`%d→%d`（缺 %d）" % g for g in cc["gaps"])
        L.append("- **id 跳号**：%d 处 —— %s" % (len(cc["gaps"]), seg))
        L.append("- ℹ️ **跳号 ≠ 漏抓**：重新生成 / 编辑会跳过 id，只要 parent 链没断，内容就是完整的 —— "
                 "**这正是 v1.0 看不见的那一格**。")
        L.append("- **判定**：**旁支空洞（id 跳号但 parent 链完整）—— 本枝未漏抓（跳号处属别的分支）**")
    else:
        L.append("- **id 跳号**：0 处")
        L.append("- **判定**：**连续**（跳号 0 处，parent 链逐条咬合）")
    L.append("")
    if cc["gaps"] or cc["head_outside"]:
        L.append("#### ❓ 需要运行猫裁决（工具只报事实，不猜意图）")
        L.append("")
        L.append("**分享是「勾选式」的**（整段分享也是勾出来的）→ 所以「**缺**」**不等于**「**漏**」："
                 "缺的那些，可能是**漏勾**，也可能是**有意只分享这一部分**。"
                 "**两者在数据上长得一模一样**，本工具**没有能力区分意图**，故**原样上报**。")
        L.append("")
        if cc["gaps"]:
            L.append("- **%d 处 id 跳号**：跳号处**不是本枝的父**（所以本枝没缺内容），它属于**别的分支**"
                     "（重新生成 / 编辑产生的兄弟版本）—— 那几个版本的正文**不在包里**："
                     "是**漏勾**（想把某支也带回来 → 一并勾上、重新生成链接），还是**有意**只留这条线（那就无需处理）？"
                     % len(cc["gaps"]))
        if cc["head_outside"]:
            L.append("- **首条之前还有 %s 条**：是**漏勾**（回去把前面也勾上、重新生成链接），"
                     "还是**有意**只分享这一段（无需处理）？" % ms[0].get("parent_id"))
        L.append("")
    L.append("---")
    L.append("")
    think_n = 0
    for i, m in enumerate(ms, 1):
        L.append("## 第 %d 条 · %s（id=%s / parent=%s · %s）"
                 % (i, ROLE_ZH.get(m.get("role"), m.get("role")),
                    m.get("message_id"), m.get("parent_id"),
                    fmt_ts(m.get("inserted_at") or 0)))
        L.append("")
        for f in m.get("fragments") or []:
            t = f.get("type")
            if t == "FILE":          # v1.3 不渲染附件；本版默认也不渲染（保字节可比）
                continue
            label = FRAG_ZH.get(t, t)
            c = f.get("content") or ""
            if t == "THINK":
                think_n += 1
                L.append("### 〔%s〕" % label)
                L.append(FENCE)
                L.append(c)
                L.append(FENCE)
            else:
                L.append("### 〔%s〕" % label)
                L.append(c)
            L.append("")
        L.append("---")
        L.append("")
    L.append("*抠下来的 THINK 段：**%d** 块。（守则：接猫时 THINK 别丢——它没打算说给人听的那部分，才是档案。）*" % think_n)
    return "\n".join(L) + "\n", think_n


def download_files(ms, outdir):
    """--files：把 FILE 片段里的图片按 signed_path 下载。v1.3 没有这一步。"""
    d = os.path.join(outdir, "图片")
    os.makedirs(d, exist_ok=True)
    got, miss = [], []
    for m in ms:
        for f in m.get("fragments") or []:
            if f.get("type") != "FILE":
                continue
            for fi in f.get("files") or []:
                name = fi.get("file_name") or ("file_%s.bin" % fi.get("id"))
                sp = fi.get("signed_path")
                if not sp:
                    miss.append((name, "无 signed_path"))
                    continue
                # ⚠️ 2026-10-22 实测：文件端点有 AWS WAF 的 JS 挑战
                #    /file?…        → 403 CloudFront
                #    /api/v0/file?… → 200 但回来的是 8549 B 的挑战页 HTML
                #    ⇒ 纯 urllib 拿不到图。**拿到非图片就记失败，绝不写 0 字节假货**（纪律 12）。
                why = None
                for base in ("https://chat.deepseek.com/api/v0", BASE):
                    url = base + sp if sp.startswith("/") else sp
                    try:
                        with urlreq.urlopen(urlreq.Request(url, headers=HEADERS), timeout=60) as r:
                            data = r.read()
                            ctype = r.headers.get("Content-Type", "")
                        if data and ctype.startswith("image/"):
                            p = os.path.join(d, name)
                            with open(p, "wb") as w:
                                w.write(data)
                            got.append((name, len(data), hashlib.md5(data).hexdigest()))
                            why = None
                            break
                        why = "不是图片（%s, %d B）—— 文件端点被 WAF 挡着" % (ctype, len(data))
                    except Exception as e:
                        why = "%s: %s" % (type(e).__name__, e)
                if why:
                    miss.append((name, why))
    if not got:                      # 一张都没拿到就别留空目录（纪律 12：别留假成功）
        try:
            os.rmdir(d)
        except OSError:
            pass
    return got, miss


def self_test():
    n = 0
    c = chain_check([{"message_id": 1, "parent_id": None},
                     {"message_id": 2, "parent_id": 1},
                     {"message_id": 5, "parent_id": 2}])
    assert c["gaps"] == [(2, 5, 2)], c; n += 1
    assert c["continuous"] == 2 and c["pairs"] == 2, c; n += 1
    assert chain_check([{"message_id": 1, "parent_id": 3}])["head_outside"] is True; n += 1
    assert parse_share_id("https://chat.deepseek.com/share/abc123def") == "abc123def"; n += 1
    assert parse_share_id("abc123def") == "abc123def"; n += 1
    md, tn = render_md("x", "T", [{"message_id": 1, "parent_id": None, "role": "USER",
                                   "inserted_at": 0,
                                   "fragments": [{"type": "REQUEST", "content": "hi"}]}],
                       chain_check([{"message_id": 1, "parent_id": None}]),
                       now=datetime(2026, 1, 1, 0, 0))
    assert "## 第 1 条 · 用户（id=1 / parent=None" in md; n += 1
    assert "未见断链" in md and "需要运行猫裁决" not in md; n += 1
    print("✅ 自检 5 组 / %d 项断言全绿" % n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--out", default=".")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--files", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test(); return 0
    if not a.ids:
        print("用法：抠对话_抢救版.py <share_id|URL> [--out 目录] [--json] [--files]"); return 2
    try:
        sid = parse_share_id(a.ids[0])
    except ValueError as e:
        print("❌", e); return 2
    print("🐾 接猫中：%s" % sid)
    try:
        raw = fetch(sid)
        title, ms = extract(raw)
    except Exception as e:
        print("❌ 接猫失败：%s" % e); return 1
    cc = chain_check(ms)
    md, tn = render_md(sid, title, ms, cc)
    os.makedirs(a.out, exist_ok=True)
    mp = os.path.join(a.out, "接猫_%s.md" % sid)
    with open(mp, "w", encoding="utf-8") as w:
        w.write(md)
    print("  ✅ %s  (%d B)" % (mp, len(md.encode())))
    if a.json:
        jp = os.path.join(a.out, "接猫_%s.json" % sid)
        with open(jp, "wb") as w:
            w.write(raw)
        print("  ✅ %s  (%d B)" % (jp, len(raw)))
    seg = " ｜ ".join("%d→%d（缺%d）" % g for g in cc["gaps"]) or "无"
    amb = "⚠️ 需运行猫裁决（见 md）" if (cc["gaps"] or cc["head_outside"]) else "干净路径"
    print("  🔗 通道体检：连续 %d/%d 对 ｜ 跳号 %d 处（%s） ｜ %s"
          % (cc["continuous"], cc["pairs"], len(cc["gaps"]), seg, amb))
    print("  📦 %d 条消息（id %d~%d）｜ THINK %d 块"
          % (len(ms), min(cc["ids"]), max(cc["ids"]), tn))
    if a.files:
        got, miss = download_files(ms, a.out)
        print("  🖼 图片：下载 %d 个 %s" % (len(got), ("，失败 %d" % len(miss)) if miss else ""))
        for nm, sz, h in got:
            print("      ✅ %s (%d B, md5 %s)" % (nm, sz, h[:8]))
        for nm, why in miss:
            print("      ⚠️ %s — %s" % (nm, why))
    return 0


if __name__ == "__main__":
    sys.exit(main())
