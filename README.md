# Monid Research · 社媒选题研究助手

把已有的小红书、抖音作品数据整理成一份能在本机打开的交互式网页报告，按作品核对指标、原作入口和研究判断。

**[下载完整包](https://github.com/VVAIppp/monid-research/releases/latest/download/monid-research-bundle.zip)** · [查看技能说明](monid-research/SKILL.md) · [查看示例数据](sample.json)

## 先试一次

需要 Python 3.10 或更高版本。解压后保留两个目录的名字，分别放到下面的位置。`~` 表示当前用户的主目录。

| 文件夹 | 放置位置 |
| --- | --- |
| `monid-research` | `~/.codex/skills/monid-research` |
| `monid-live` | `~/Documents/ChatGPT/爆款选题实验室/monid-live` |

如果已有同名目录，先备份。把 `sample.json` 留在解压目录。在该目录打开终端，用下面的命令生成第一份报告。示例使用虚构的露营数据，离线运行，不消耗 Monid 额度。

**Windows PowerShell**

```powershell
python -B -X utf8 "$HOME/.codex/skills/monid-research/scripts/publish.py" sample.json --out demo --no-open
```

**macOS / Linux**

```sh
python3 -B -X utf8 "$HOME/.codex/skills/monid-research/scripts/publish.py" sample.json --out demo --no-open
```

打开 `demo` 文件夹里的 HTML 文件即可查看。正文可离线阅读，打开平台原作或搜索需要网络。要检查安装是否完整，可以在已安装的 `monid-research` 目录运行 `python -B -X utf8 scripts/selftest.py`。使用 macOS 或 Linux 时把 `python` 换成 `python3`。

## 在 Codex 里使用

新开一个对话，附上已脱敏的数据文件，试着这样说：

> 用 $monid-research 分析我附上的作品数据，只用现有数据，不联网、不付费。按平台分别统计，找出最值得复拍的一个题材，列出支持和反对的例子，说明下一条怎么验证，生成本地网页报告。

想换成自己的数据，先看[输入格式与报告检查](monid-research/references/报告接口.md)。每次生成新报告请换一个输出目录。

## 包含哪些内容

- **研究技能**　选题判断、样本去重、费用记录、原作链接核对和异常恢复。
- **离线报告组件**　网页模板、数据整理、二维码生成与 HTML 检查。二维码组件随附[原许可](monid-live/vendor/qrcode/LICENSE)。
- **使用范围**　这是独立的社区工具。在线取数需要自行配置 Monid 访问方式与授权。包内不含账号、密钥、在线采集客户端或付费额度。

公开分享自己的报告前，请移除私有分享参数，检查二维码、链接和正文，避免上传原始记录、凭据和本地账本。
