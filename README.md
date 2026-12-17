# 接猫工具链

## 为什么做这个

从 2026 年 11 月 15 日开始，DeepSeek 经常限额，我就想了个办法：把它转移到 RikkaHub 上继续聊，于是把这个方法做成了开源工具。

官方导出对我太麻烦：每开一个新对话，难道都要把全部聊天记录重新导出、打成压缩包，再解压移过去？这个工具换了个做法：在 DeepSeek 里长按消息，勾选想带走的对话，复制分享链接交给它，就能生成一个可以直接导入 RikkaHub / Chatbox 的包。想导哪条导哪条，不用为了一个新对话把全部历史重新搬一遍。另外也支持多条链接合并、保留或去掉思考链、导入前体检格式。只读公开分享链接，不需要账号密码。

## 顺便推荐 RikkaHub

如果你也想在手机上随时接着聊，推荐试试 RikkaHub。它是一个图形化的 AI 聊天客户端，比官方的 DSH（DeepSeek Harness）更轻量，更适合在手机上运行，随时拿起就能聊。欢迎大家使用。

## 使用流程

### 1. 在 DeepSeek 里复制分享链接

长按一条消息进入多选：可以全选，也可以只勾选几组想要的对话。重点步骤是点底部的“复制链接”，再把链接粘贴给工具。

![DeepSeek 复制分享链接步骤](docs/demo-share-steps.png)

### 2. 生成导入包并体检

```bash
# 把分享链接转成 Chatbox / RikkaHub 可导入的 zip
python3 转Chatbox包.py "<分享链接>" -o 导入.zip

# 体检导入包（可选，建议导入前跑一遍）
python3 体检Chatbox包.py 导入.zip
```

下面是合成示例的运行结果，不含真实聊天：

![转换演示](docs/demo-convert.png)

![体检演示](docs/demo-check.png)

仓库里也放了一份合成示例包，可直接拿来试导入：`examples/示例_导入.zip`。

### 3. 在 RikkaHub 里导入

打开 RikkaHub 设置 → 下滑找到“数据备份” → 在“备份与恢复”页面的“从其他 APP 导入”里点“从 ChatBox 导入”，然后在文件选择器里选中刚生成的 zip。

<img src="docs/rikka-1-settings.jpg" width="300" alt="RikkaHub 设置">
<img src="docs/rikka-2-data-backup.jpg" width="300" alt="RikkaHub 数据备份">
<img src="docs/rikka-3-chatbox-import.jpg" width="300" alt="从 ChatBox 导入">

## 生成的包在哪里？

- 默认输出到**当前工作目录**下的 `deepseek_导入.zip`。
- 用 `-o` 可以指定路径，例如手机里放到 Download：`-o /sdcard/Download/deepseek_导入.zip`。
- 点“从 ChatBox 导入”后会弹系统文件选择器；进到保存 zip 的文件夹，选中它即可。如果找不到，先把 zip 拷到 Download 等文件管理器容易看到的位置。

## 导入后的标题怎么来的？

工具会先自动起一个标题：取你发给 DeepSeek 的第一句文字，太长只留前 24 个字；如果第一句只有图片没文字，就取下一句文字。没有可用文字时，用 `DeepSeek 对话 <share_id>`。

导入 RikkaHub 后可以自己改：点对话页顶部的标题，弹出“编辑标题”，改完点保存即可。

<img src="docs/rikka-4-edit-title.jpg" width="300" alt="点击 RikkaHub 对话标题">
<img src="docs/rikka-5-edit-title-dialog.jpg" width="300" alt="编辑标题弹窗">

## 离线自检与报错怎么看

不用联网也能检查脚本是否还正常：

```bash
python3 抠对话_抢救版.py --self-test
python3 转Chatbox包.py --self-test
python3 体检Chatbox包.py --self-test
```

如果抓取或转换时报错，先看提示：

- “这个分享链接打不开了：biz_code=…”或“没有对话内容 / 没有消息”：通常是分享已过期、被删除、没有公开，或者没勾选对话。回 DeepSeek 重新生成一条分享链接再试。
- “接口返回里没有 data …”或“接口返回的不是合法 JSON”：可能是网络被拦截，或官方改了接口；先重试，还是不行就说明接口变了。
- “HTTP …”或“抓取失败”：多半是网络问题，检查网络后重试一次。

## 注意事项（预警）

- **分叉对话只能导出当前勾选的分支。** 在 DeepSeek 的多选界面勾选哪条，分享链接里就只有那条；无法把同一个分叉口的两条分支同时打进一个包。要保留另一条，需要回 DeepSeek 勾选另一分支，重新生成分享链接。
- **之前上传的图片/文件不会跟着进包。** 工具只记录附件文件名（导入后消息里会显示类似 `［附件：xxx.jpg］` 的占位），不下载图片本体。导入 RikkaHub 后，可以根据显示的附件文件名去手机里找到原图，再手动重新发给它。
- **思考链默认保留**；加 `--no-think` 可去掉，减少续聊时的 input token。
- **同一会话 id 已导入会被 RikkaHub 跳过**；想并存多份，加 `--tag 副本2`。
- 只处理公开分享链接，不需要账号密码；官方接口或导入格式更新后工具可能失效。
- 时间默认按本机时区显示，可用 `TZ=Asia/Shanghai python3 ...` 指定。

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

# 默认在当前目录生成 deepseek_导入.zip
python3 转Chatbox包.py "<分享链接>"

# 合并多条分享链接，并去掉思考链
python3 转Chatbox包.py "<链接1>" "<链接2>" --no-think -o 合并.zip

# 体检
python3 体检Chatbox包.py 导入.zip
```

也可以直接传 `share_id`，或用 `--from-json 接猫_xxx.json` 离线转换。
