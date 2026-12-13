# FaintOCR Demo

`main.py` 用于手动输入英文、离线演示、查看请求和调试标注。自 6.2.0 起，Demo 和主程序都使用 `ia_learning_core` 的 `LearningController` 与 `LearningWidget`，共用标注、速览、详解和追问流程。提示词编辑器位于 `prompt_editor.py`，JSON 定位工具位于 `diagnostics.py`，样例位于 `demo_data.py`。三者仅由 Demo 加载。

## 依赖

Demo 只需要 Qt 界面，见 `requirements-demo.txt`（`PySide6-Essentials==6.12.0`）。核心与视图只用 QtCore / QtGui / QtWidgets，不需要 PySide6 元包、WebEngine、Pdf 或 Addons；OCR 相关依赖属于 `projects/faintocr`（`requirements-faintocr.txt`）。

公共包已可通过 `pyproject.toml` 安装，入口会优先使用已安装的包，未安装时才回退到仓库内 `packages/`：

```powershell
.venv\Scripts\python.exe -m pip install -e .
```

5.4.3 回归对照默认读取仓库的 `hover-isolation/snapshots/old.py`，也可通过 `FAINTOCR_REFERENCE_PATH` 指定文件。

主窗口提供四个提示词编辑页，分别对应标注（`annotation.txt`）、速览（`explanation.txt`）、详解（`detail.txt`）和追问（`followup.txt`）。请求读取当前编辑内容，点“保存提示词”后写入本地文件。修改详解提示词后重新打开面板会使用新提示词，追问提示词在下一次发送时生效。各页都支持重新加载及未保存修改提醒。

从工作区根目录运行：

```powershell
.venv\Scripts\python.exe projects/faintocr-demo/main.py
```

已在 Python 3.14.10 和 `requirements-demo.txt` 锁定的 PySide6-Essentials 6.12.0 下通过 Qt 离屏启动、窗口绘制、离线标注、提示词编辑及模拟网络流程测试。真实 API 调用及实际鼠标拖动未验证。

## 字幕速览与详解

单击标注即可显示半透明速览。卡片不接收鼠标事件，也不抢键盘焦点。暖金、青蓝和紫色分别沿用单词、表达和语法的字幕配色。速览最多显示 96 个字符，完整速览文本可在主窗口查看。

再次点击同一标注或直接双击即可展开详解。字幕窗右下角的“详解”按钮可收起或重新打开上一次选择的详解，尚未选择时会提示选择标注。面板随字幕窗移动、置顶和隐藏。流式标注期间可查看已完成的标注，点击尚未补齐属性的标注后会等到属性到达再请求。面板优先放在字幕右侧，空间不足时自动换边。两层都不改变字幕排版。点击字幕空白处或按 Esc 关闭。离线演示提供六项本地详解与例句，不开放联网追问。

联网时，首次单击先显示卡片，等系统双击间隔结束再发速览请求。直接双击只请求详解。速览使用 `explanation.txt`，详解与追问分别使用 `detail.txt` 与 `followup.txt`，支持 Markdown 正文。输入问题后按 Enter 或点击发送。对话按当前文档、标注和打开面板时的模型分开，追问携带原文、所选标注、首次详解及最近五轮问答。失败可重试。发送快照包含问题及对话上下文，只保存在本次运行的内存中。

## 提示词与密钥

提示词位置按 `ia_learning_core.prompt_dir()` 解析：`IA_PROMPT_DIR` 环境变量 → 源码检出时的包内 `prompts/`（改动随 Git 记录）→ 安装后的用户目录 `%APPDATA%\IA\ia-learning-core\prompts\`（首次从包内默认值复制）。Demo 使用当前编辑区草稿，正式版只读取已保存的文件。安装包更新时保留用户修改的提示词。

程序仅在启动时读取本地密钥并填入输入框，顺序为 `DEEPSEEK_API_KEY` → `IA_LEARNING_CONFIG_PATH` → 用户配置目录 → 仓库根目录。显式配置路径无效时不会回退。此后标注与解释请求只使用输入框当前的完整密钥；清空后提示输入，不再读取本地配置。输入框使用原生密码模式，逐位显示圆点；点击右侧“显示／隐藏”按钮切换完整密钥的可见性，支持正常输入、选择和编辑。可用 Ctrl+A 后粘贴替换完整密钥。密钥不会写入配置文件、请求体或界面历史。
