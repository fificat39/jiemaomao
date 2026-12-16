# 接猫工具链

把 DeepSeek 公开分享对话按需打包成 Chatbox / RikkaHub 可导入包。

与官方"全量导出再解压"不同，它支持：给一条分享链接就随时单独打包，不必导出全部历史；多条链接可以合并；思考链可选保留或去掉；自动体检导入包格式。只读取公开分享链接，不登录账号，也不伪造附件下载。

## 工具

| 文件 | 作用 |
|---|---|
| `抠对话_抢救版.py` | 抓取分享对话，输出 Markdown / 原始 JSON，并做 parent 链连续性体检 |
| `转Chatbox包.py` | 转成 Chatbox backup v2（`.zip`），RikkaHub 可直接导入 |
| `体检Chatbox包.py` | 导入失败时，逐条检查 zip 是否符合 RikkaHub 的导入要求 |
| `转录附件.py` | 用 DeepSeek Files API 把 doc/docx/pdf/ppt/pptx 版面解析成 Markdown + LaTeX（需 API key，会产生费用） |

## 快速开始

```bash
# 抓取一条分享对话，保存 Markdown 和原始 JSON
python3 抠对话_抢救版.py "<分享链接>" --out 样本 --json

# 转成 Chatbox / RikkaHub 可导入的 zip
python3 转Chatbox包.py "<分享链接>" -o 导入.zip

# 合并多条分享链接，并去掉思考链
python3 转Chatbox包.py "<链接1>" "<链接2>" --no-think -o 合并.zip

# 体检导入包
python3 体检Chatbox包.py 导入.zip
```

也可以直接传 `share_id`，或用 `--from-json 接猫_xxx.json` 离线转换。

## 说明与边界

- 只处理公开分享链接，不需要账号密码。
- 附件只如实记录文件名元数据，不包含文件本体；正文可用本地文件或 `转录附件.py` 自行补充。
- 思考链默认保留；`--no-think` 可去掉，减少续聊时的 input token。
- RikkaHub 导入前会检查会话 id，已存在就跳过；想同时保留多份，加 `--tag 副本2` 换 id。
- 时间默认按本机时区显示，可用 `TZ=Asia/Shanghai python3 ...` 指定。
- 接口与导入格式来自实测，官方更新后可能失效。
