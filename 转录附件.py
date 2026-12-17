#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""转录附件.py —— 把 .doc/.docx/.pdf/ppt/.pptx 交给 DeepSeek Files API 版面解析，转成 Markdown+LaTeX

用法
    python3 转录附件.py <文件或目录> [-o 输出目录] [--key sk-xxx]
    （也可用环境变量 DEEPSEEK_API_KEY）

说明
    调用的是 DeepSeek 服务端版面解析（purpose=rich_layout_recognition），会产生 API 费用。
    模型看到的是页面版面，公式转成 LaTeX，适合数学文档与表格。
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

API = "https://api.deepseek.com"
BETA = "files-api-2025-04-14"
LAYOUT_EXTS = {"pdf", "doc", "docx", "ppt", "pptx"}
SYS = ("你是排版转录员。把文件内容原样转成 Markdown，所有数学公式用 LaTeX"
       "（行内 $...$，独立 $$...$$）。不要解答、不要概括、不要加任何评论。"
       "题号、分值、括号说明都保留。表格用 Markdown 表格。")


def multipart(fields, file_path):
    boundary = "----ds" + uuid.uuid4().hex
    body = []
    for k, v in fields.items():
        body.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                     % (boundary, k, v)).encode())
    name = os.path.basename(file_path)
    body.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
                 "Content-Type: application/octet-stream\r\n\r\n" % (boundary, name)).encode())
    body.append(open(file_path, "rb").read())
    body.append(("\r\n--%s--\r\n" % boundary).encode())
    return b"".join(body), "multipart/form-data; boundary=" + boundary


def upload(key, path):
    ext = path.rsplit(".", 1)[-1].lower()
    purpose = "rich_layout_recognition" if ext in LAYOUT_EXTS else "user_data"
    data, ctype = multipart({"purpose": purpose}, path)
    req = urllib.request.Request(API + "/anthropic/v1/files", data=data, method="POST",
                                 headers={"x-api-key": key, "anthropic-beta": BETA,
                                          "content-type": ctype})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read().decode())


def transcribe(key, file_id, max_tokens=8000, temperature=0):
    body = {"model": "deepseek-flash", "max_tokens": max_tokens, "temperature": temperature,
            "thinking": {"type": "disabled"}, "system": SYS,
            "messages": [{"role": "user", "content": [
                {"type": "document", "source": {"type": "file", "file_id": file_id}},
                {"type": "text", "text": "把这份文件完整转录成 Markdown + LaTeX。"}]}]}
    req = urllib.request.Request(API + "/anthropic/v1/messages",
                                 data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", "x-api-key": key,
                                          "anthropic-version": "2023-06-01", "anthropic-beta": BETA})
    with urllib.request.urlopen(req, timeout=600) as r:
        j = json.loads(r.read().decode())
    text = "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text")
    return text, j.get("stop_reason"), j.get("usage")


def http_hint(code):
    return {
        401: "API key 无效或没权限",
        402: "余额不足或需要付费",
        403: "没有权限使用该模型或接口",
        413: "文件太大",
        429: "请求太频繁，稍后再试",
    }.get(code, "检查网络和 API key 后重试")


def pick_output(outdir, name):
    """返回 (输出路径, 是否已有同一来源的成品可跳过)。"""
    stem, ext = os.path.splitext(name)
    ext = ext.lstrip(".")
    for cand in (stem + ".md", "%s.%s.md" % (stem, ext)):
        p = os.path.join(outdir, cand)
        if not os.path.exists(p):
            return p, False
        try:
            with open(p, encoding="utf-8", errors="ignore") as f:
                head = f.read(240)
        except OSError:
            head = ""
        if os.path.getsize(p) > 200 and ("转录自：%s ｜" % name) in head:
            return p, True
    k = 2
    while True:
        p = os.path.join(outdir, "%s.%s_%d.md" % (stem, ext, k))
        if not os.path.exists(p):
            return p, False
        k += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("-o", "--out", default="转录")
    ap.add_argument("--key", default=os.environ.get("DEEPSEEK_API_KEY", ""))
    ap.add_argument("--max-tokens", type=int, default=8000)
    ap.add_argument("--temperature", type=float, default=0.0,
                    help="默认 0：转录要可复现，不要采样（实测 T=1 会有小幅波动）")
    args = ap.parse_args()
    if not args.key:
        sys.exit("缺 key：--key 或 DEEPSEEK_API_KEY")
    if not os.path.exists(args.target):
        sys.exit("找不到输入文件或目录：%s" % args.target)

    if os.path.isfile(args.target):
        ext = args.target.lower().rsplit(".", 1)[-1] if "." in args.target else ""
        if ext not in LAYOUT_EXTS:
            sys.exit("不支持的文件类型：%s（支持：%s）" % (args.target, "、".join(sorted(LAYOUT_EXTS))))
        targets = [args.target]
    else:
        targets = [os.path.join(args.target, f) for f in sorted(os.listdir(args.target))
                   if f.lower().rsplit(".", 1)[-1] in LAYOUT_EXTS]
        if not targets:
            print("❌ 目录里没有支持的文件（支持：%s）" % "、".join(sorted(LAYOUT_EXTS)))
            return 1
    os.makedirs(args.out, exist_ok=True)
    ok = skipped = failed = 0
    for path in targets:
        name = os.path.basename(path)
        dst, already = pick_output(args.out, name)
        if already:
            print("⏭  已有，跳过：%s" % name)
            skipped += 1
            continue
        t0 = time.time()
        try:
            meta = upload(args.key, path)
            fid = meta.get("id")
            if not fid:
                raise RuntimeError("上传成功但接口没返回 file_id，无法继续转录")
            text, stop, usage = transcribe(args.key, fid, args.max_tokens, args.temperature)
            tries = 0
            while stop == "max_tokens" and tries < 2:      # 被输出上限截断就加预算重来，别留下半份
                tries += 1
                print("   ⚠️ 截断了（%d 字），加预算重试 %d/2" % (len(text), tries))
                text, stop, usage = transcribe(args.key, fid, args.max_tokens * (2 ** tries))
            if stop == "max_tokens":
                raise RuntimeError("加上重试后仍然被截断（只拿到 %d 字），没有写出半份文件" % len(text))
            if not text or not text.strip():
                raise RuntimeError("接口没有返回正文（stop=%s），没有写出空文件" % stop)
            header = ("<!-- 转录自：%s ｜ file_id=%s ｜ 由 转录附件.py 生成 -->\n\n"
                      % (name, fid))
            tmp = dst + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(header + text)
                os.replace(tmp, dst)
            except Exception:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            ok += 1
            print("✅ %s  %d 字  stop=%s  in=%s out=%s  %.1fs"
                  % (name, len(text), stop, (usage or {}).get("input_tokens"),
                     (usage or {}).get("output_tokens"), time.time() - t0))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:200]
            print("❌ %s  HTTP %s（%s）%s" % (name, e.code, http_hint(e.code), ("：" + body) if body else ""))
            failed += 1
        except Exception as e:
            print("❌ %s  %s" % (name, e))
            failed += 1
    print("—— 成功 %d ｜ 跳过 %d ｜ 失败 %d ｜ 共 %d，输出在 %s"
          % (ok, skipped, failed, len(targets), args.out))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
