# FaintOCR Demo

`main.py` 用于手动输入英文、离线演示、查看请求和调试标注。自 6.2.0 起，Demo 和主程序都使用 `ia_learning_core` 的 `LearningController` 与 `LearningWidget`，共用标注、速览、详解和追问流程。提示词编辑器位于 `prompt_editor.py`，JSON 定位工具位于 `diagnostics.py`，样例位于 `demo_data.py`。三者仅由 Demo 加载。

## 依赖

Demo 只需要 Qt 界面，见 `requirements-demo.txt`（`PySide6-Essentials==6.12.0`）。核心与视图只用 QtCore / QtGui / QtWidgets，不需要 PySide6 元包、WebEngine、Pdf 或 Addons；OCR 相关依赖属于 `projects/faintocr`（`requirements-faintocr.txt`）。

公共包已可通过 `pyproject.toml` 安装，入口会优先使用已安装的包，未安装时才回退到仓库内 `packages/`：

```powershell
.venv\Scripts\python.exe -m pip install -e .
```

5.4.3 回归对照默认读取仓库的 `hover-isolation/snapshots/old.py`，也可通过 `FAINTOCR_REFERENCE_PATH` 指定文件。

主窗口提供三个提示词编辑页，分别对应标注与速览（`annotation.txt`）、详解（`detail.txt`）和追问（`followup.txt`）。请求读取当前编辑内容，点“保存提示词”后写入本地文件。修改详解提示词后重新打开面板会使用新提示词，追问提示词在下一次发送时生效。各页都支持重新加载及未保存修改提醒。

从工作区根目录运行：

```powershell
.venv\Scripts\python.exe projects/faintocr-demo/main.py
```

已在 Python 3.14.10 和 `requirements-demo.txt` 锁定的 PySide6-Essentials 6.12.0 下通过 Qt 离屏启动、窗口绘制、离线标注、提示词编辑及模拟网络流程测试。真实 API 调用及实际鼠标拖动未验证。

## 字幕速览与详解

悬停标注即可显示随标注返回的速览，无需单独请求。暖金、青蓝和紫色分别对应单词、短语和语法。单词显示美式音标、词性标记与英汉简释，短语显示整体释义，语法显示细分规则。使用旧版 JSON 或自定义提示词时，缺少 `preview` 的标注仍能打开详解。

单击标注或速览，卡片在原位横向展开。单词和表达只讲本句义，语法只讲当前细分规则。宽屏将释义或规则与双语例句并排显示，窄屏使用单栏，空间不足时缩放以显示完整内容。鼠标移向面板时可跨过空隙，转向别处或进入面板后移出会自动收起。点击字幕空白处或按 Esc 也能关闭。离线演示提供六项本地详解与例句，不开放联网提问。

联网详解携带英文全文、原句、实际标注片段及第一层速览。流式标注期间，提前单击会等到该项属性收齐再请求。程序按详解 JSON 中已收齐的字段排版。

再次单击同一标注、双击标注或点击字幕窗的「详解」按钮进入 AI 面板。未选中标注时可以围绕整段英文提问。输入框不会自动填入引用内容，按 Enter 或点击「发送」提交问题。下方三条快捷提问按类型切换，点击立即发送并保留草稿。

AI 对话携带已有详解及最近五轮完整问答，回答按 Markdown 流式显示。对话与草稿按文档、标注、详解提示词和模型分开。断流可重试，残缺回答不会进入对话历史。发送快照包含问题及上下文，只保存在本次运行的内存中。

## 提示词与密钥

提示词位置按 `ia_learning_core.prompt_dir()` 解析：`IA_PROMPT_DIR` 环境变量 → 源码检出时的包内 `prompts/`（改动随 Git 记录）→ 安装后的用户目录 `%APPDATA%\IA\ia-learning-core\prompts\`（首次从包内默认值复制）。Demo 使用当前编辑区草稿，正式版只读取已保存的文件。安装包更新时保留用户修改的提示词。

Demo 与 FaintOCR 共用[本地密钥配置](../../README.md#deepseek-api-key)。启动时读取，默认打码只读。点击「显示」只能查看。请手动编辑本地密钥文件后重启程序。
