# ctxpack

> 把整个代码仓库打包成一份 LLM 友好的上下文文件 —— 零依赖、纯 Python、一条命令。

[![CI](https://github.com/bluehy135/ctxpack/actions/workflows/ci.yml/badge.svg)](https://github.com/bluehy135/ctxpack/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen.svg)](pyproject.toml)

**English**: `ctxpack` packs a repository into one LLM-friendly context file (Markdown, XML or plain text), respecting `.gitignore`, skipping binaries and oversized files, and reporting a token estimate. Pure Python standard library, no third-party dependencies.

## 解决什么问题

把代码交给 ChatGPT / Claude / Qoder / DeepSeek 等大模型时，手动复制几十个文件既慢又容易漏。`ctxpack` 一条命令即可：

- 生成**目录树 + 全部源码**的单文件上下文（Markdown / XML / 纯文本）
- 自动遵守 **`.gitignore`**，并内置忽略 `node_modules`、`dist`、`__pycache__`、各类 lock 文件、编译产物等
- 自动跳过**二进制文件**和**超大文件**
- 估算 **Token 数量**，帮助判断是否超出模型上下文窗口
- 支持 `--include` / `--exclude` 精确筛选文件

## 安装

```bash
# 从 GitHub 安装
pip install git+https://github.com/bluehy135/ctxpack.git

# 或者克隆后安装
git clone https://github.com/bluehy135/ctxpack.git
cd ctxpack
pip install -e .
```

不安装也可直接运行，在仓库目录下执行 `python -m ctxpack`。

## 快速开始

```bash
# 把当前目录打包成 context.md
ctxpack . -o context.md

# 只打包 Python 和 Markdown 文件，排除测试
ctxpack . --include "*.py,*.md" --exclude "tests/*" -o context.md

# 输出 XML 格式（适合程序化处理或贴入结构化提示词）
ctxpack . -f xml -o context.xml

# 输出到标准输出，方便管道处理
ctxpack . --max-file-size 256 | head
```

输出示例（Markdown）：

````markdown
# Repository context: my-project

> Packed by ctxpack 1.0.0 · 12 files · 48.2 KB · ~12,300 tokens (estimated)

## Directory structure

```text
.
├── src/
│   ├── __init__.py
│   └── main.py
└── README.md
```

## Files

### `README.md`

```markdown
# My Project
```

### `src/main.py`

```python
print("hello")
```

## Skipped files

- `img.bin` (binary)
- `dist/bundle.js` (skipped by ignore rules)
````

## 命令行参数

```text
usage: ctxpack [path] [options]

positional arguments:
  path                  要打包的目录（默认当前目录）

options:
  -o, --output FILE     输出文件；省略或写 "-" 则输出到标准输出
  -f, --format FORMAT   输出格式：md（默认）| xml | plain
  --include GLOB        只包含匹配的文件（可重复、可用逗号分隔）
  --exclude GLOB        排除匹配的文件（可重复、可用逗号分隔）
  --max-file-size KB    单文件大小上限，默认 512 KB
  --max-total-size KB   打包总大小上限，0 表示不限
  --hidden              包含默认跳过的隐藏文件和目录（如 .env）
  --no-gitignore        不读取 .gitignore
  --no-default-ignore   不启用内置忽略规则
  --no-tree             不输出目录树
  -q, --quiet           不打印汇总行
  --version             显示版本号
```

## 默认行为说明

- **`.gitignore`**：递归读取每一级目录的 `.gitignore`，支持 `*`、`?`、`**`、`[a-z]`、`dir/`、`/anchored`、`!negation`。
- **内置忽略**：`.git`、`node_modules/`、`dist/`、`build/`、`__pycache__/`、`.venv/`、各类 lock 文件、`*.min.js`、`*.pyc`、二进制产物等（见 [ctxpack/gitignore.py](ctxpack/gitignore.py)）。`.gitignore` 中的 `!` 规则可以解除内置忽略。
- **隐藏文件**：默认跳过所有以 `.` 开头的文件和目录，但保留 `.gitignore`、`.editorconfig`、`.dockerignore`、`.gitattributes` 以及 `.github/`；使用 `--hidden` 可全部包含。
  > 注意：`--hidden` 会包含 `.env` 等可能含有密钥的文件，请确认输出内容不会外泄。
- **二进制检测**：含 NUL 字节或无法按 UTF-8 / GB18030 解码的文件会被跳过并记录原因。
- **Token 估算**：中日韩字符约 1 字 1 token，其余字符约 4 字符 1 token，仅为粗略估计，实际值取决于模型分词器。

## 作为 Python 库使用

```python
from ctxpack.pack import pack, render_markdown

result = pack(".", include=("*.py",), max_file_size=256 * 1024)
print(result.total_tokens, len(result.files))
open("context.md", "w", encoding="utf-8").write(render_markdown(result))
```

## 开发与测试

```bash
python -m unittest discover -s tests -v
```

项目结构：

```text
ctxpack/
  gitignore.py   # .gitignore 规则解析与匹配
  pack.py        # 文件收集、过滤、渲染（md / xml / plain）
  cli.py         # 命令行入口
tests/
  test_gitignore.py
  test_pack.py
```

## License

[MIT](LICENSE)
