# IA Learning Core

`LearningController` 与 `LearningWidget` 由 FaintOCR 和 Demo 共同使用。两个程序各自创建实例，不需要进程间通信。

| 模块 | 责任 |
| --- | --- |
| `core.py` | 标准库实现的请求、解析、后台任务及提示词文件读写 |
| `settings.py`、`session.py` | 模型、运行时设置读取、对话历史 |
| `controller.py` | 管理单个学习文档、选择、本地速览、详解请求、缓存和事件轮询 |
| `view.py`、`subtitle.py` | Qt 排版和绘制、悬停、选中、跨行定位及浮窗联动 |
| `explanations.py`、`entries.py` | 速览与详解面板、双解词条和语法规则排版、AI 追问 |
| `prompts/` | 标注与速览、详解、追问，另保留旧版独立解释提示词 |

## 接入方式

宿主在 Qt 主线程创建 `LearningWidget`，用 `LearningSettings` 提供模型、密钥和提示词读取函数。调用 `LearningController.set_text(text)` 可仅显示文本并使旧请求失效，`annotate(text)` 会发起标注。控制器持有 `LearningCore` 并轮询事件，退出时调用 `close()`。Demo 订阅请求快照及标注事件，正式版只传入 OCR 选出的英文。

`LearningWidget.prefix` 和 `suffix` 可放置双语字幕的另一种语言。仅在排版时平移范围，业务数据与模型消息中的下标始终相对于英文。标注请求串行执行，最多保留一个尚未执行的请求。文档版本变化会丢弃排队的旧任务及迟到的结果。`cache_size` 控制跨文档标注缓存，默认关闭，正式版设为 64。

## 流式标注

标注请求默认使用 SSE 流式传输；每个非空内容增量在后台线程解析，
从累计 JSON 中读取已闭合字段。解析快照存入单槽邮箱，`poll()` 每轮只取最新
快照（生成中为 `partial=True`），不会重放历史增量。完成与失败携带最后文档，
主线程仅应用快照；标注未变化时不重建视图，只有范围、层级或原文变化才重新排版。`annotated` 字符串完整后，以 source 定位原句，并将标注文本与原句逐字校验，立即渲染
可验证的标签范围；不等待句子对象或 `annotations` 数组闭合。属性未到达时显示
“属性接收中”，暂不请求解释，完整属性记录到达后补齐；最终结果仍按原规则校验。
不补猜未完成的 JSON 字段。宿主必须保持生成状态，直到收到最终成功或失败事件；
断流时保留预览，但提示结果不完整。
默认传输支持 `request_annotations(key, payload, on_delta=callback)`，回调接收累计文本；
原有注入的双参数 transport 仍返回完整响应体。旧 revision 的增量和终态均被丢弃。

## 速览、流式详解和 AI 追问

悬停、单击、再次单击或双击标注分别显示 `LearningWidget.preview`、`detail` 和 `panel`。前两层不获取键盘焦点。详解从速览位置横向展开，按可用空间调整列数、宽高和绘制比例，不使用滚动条。第三层复用已有或正在生成的详解，在同一阅读区继续对话。字幕窗的「详解」按钮直达第三层，快捷提问由 `suggested` 信号直接发送，输入框保留草稿。

`annotations` 中的每条记录可携带 `preview`。属性对象闭合后，悬停即可显示本地速览。单词使用 `ipa`、`pos`、`zh`、`en`，短语只用 `zh`、`en`，语法用 `pos`、`zh` 表示细分名称和规则。`preview_fields(item)` 和 `preview_text(item)` 过滤无关字段并限制显示长度，保留 `item['annotation']` 的原始内容。旧记录缺少速览时仍可单击请求详解。两个入口均不再自动调用独立的 `explain()`。

`LearningCore.discuss(number, prompt, model, turns, key=..., detail_prompt=...)` 用于详解与追问。首条用户消息包含 `english` 全文和所选 `annotation`，其中包括 `source`、`spans` 和已有的 `preview`。首次详解传空的 `turns`。追问时使用独立提示词，传入已有回答及新问题，并用 `detail_prompt` 指定首次详解的提示词。未选中标注时，传入 `number=None` 和问题，`annotation` 为 `null`。同一会话的请求串行发送。

默认传输使用 SSE。`poll()` 的 `discussion` 事件以 `partial=True` 表示生成中，每轮每个会话只取最新进度。详解要求 JSON，`data` 为已收齐字段的累计字典。AI 对话省略 `response_format`，直接显示累计 Markdown 正文。

- 单词和表达都只返回一个 `sense`，包含 `ipa`、`pos`、`en`、`zh`、`phrases` 和 `examples`。表达只解释整体。
- 语法只返回一个 `grammar`，包含 `name`、`rule`、`pattern` 和 `examples`。
- 最多展示一组搭配和两组双语例句。兼容旧版 `senses` 数组时仅保留 `role` 为 `context` 的记录，忽略 `core` 和 `extension`。旧版 `explanation` 文本仍可用于自定义详解。

只有成功的终态写入对话历史。断流、截断或格式错误可重试。会话令牌由文档版本、句序号、句内 ID、原文范围、标准形式、子类、详解提示词和模型名组成，标注下标变化时仍可识别同一条目。关闭浮窗后进度仍归属原会话，不会自动重开浮窗。

## 安装

工作区提供 `pyproject.toml`（setuptools 后端），包目录为 `packages/`，提示词通过 `package-data` 随包分发：

```powershell
.venv\Scripts\python.exe -m pip install -e .
```

可选依赖：`demo`、`faintocr`、`dev`（`pip install -e ".[demo]"`）。构建出的 wheel 包含 `prompts/` 下的标注、速览、详解和追问文件。

## 提示词

`prompt_path('annotation.txt')` / `prompt_path('explanation.txt')` 返回当前可编辑文件：

1. `IA_PROMPT_DIR` 环境变量；
2. 源码检出（包目录旁有 `.git`）时是包内 `prompts/`；
3. 安装后的包使用 `%APPDATA%\IA\ia-learning-core\prompts\`，首次使用时从包内默认值复制。同目录的 `*.default.sha256` 记录上次默认值的摘要。只有内容仍与旧默认值一致时才自动更新，显式配置的目录和已修改的副本保留原样。

`PromptFile.save()` 检查空内容和外部修改后保存；源码检出时的历史由 Git 记录。应用通过 `prompt_path()` 指定文件，不扫描目录或选择版本。

## 密钥

`core.config_candidates()` 给出密钥文件优先级：`IA_LEARNING_CONFIG_PATH` → 用户配置目录 `%APPDATA%\IA\ia-learning-core\` → 仓库根目录；设置了 `IA_LEARNING_CONFIG_PATH` 时只使用该文件，文件不存在直接报错，不回退到后面的位置。`DEEPSEEK_API_KEY` 环境变量优先于这些文件；`LearningCore.annotate(...)` 与 `explain(...)` 的关键字参数 `key` 优先级最高。资源和配置定位不依赖工作目录。

提示词编辑器仅位于 Demo，正式版通过同一套路径读取已保存的文件。

## 标注容错

标注输出恢复 `source` 字段，用于定位原句和校验标注文本。缺少该字段的历史输出仍兼容读取，从 `annotated` 推导原句。按输入顺序定位，
不做模糊文本匹配；当前句失败后，后续句可通过剩余原文的唯一精确匹配恢复，明确提示遗漏。解释请求中的 `annotation.source` 由程序补齐。

容错渲染优先保留可验证范围：标签缺少 `#` 或含多余空白时，结合原文精确对齐恢复并提醒；
原始 JSON 与定位坐标不改写。属性缺失仍显示标签层级与原文片段，暂不请求解释。
无法确定边界的 ID 被单独跳过，其他可验证标注继续显示。

### 悬停文字渲染

AnnotatedTextView 保留 QTextLayout 的塑形、换行、UTF-16 索引及标注格式，
在重新布局时缓存 QRawFont 字形轮廓；静止和悬停均以抗锯齿路径绘制，
避免原生文字纵向像素对齐导致的小数位移阶梯。轮廓渲染的锐利度可能与原生文字不同。
动画使用 16ms QTimer + monotonic，默认 128ms、1 逻辑像素、QEasingCurve.OutCubic。
文字和标注使用同一 lift。字体、内容、宽度或图层变化时重新布局并更新轮廓缓存。

### 动画配置与绘制范围

```python
from ia_learning_core.view import HoverAnimationConfig
from PySide6.QtCore import QEasingCurve

view.set_hover_animation(HoverAnimationConfig(
    height_px=1.0,
    duration_ms=128,
    easing=QEasingCurve.Type.OutCubic,
))
```

配置不可变，拒绝负数、非有限数和自定义曲线占位符；每次悬停开始时取快照，
运行中的动画不受后续设置影响。0ms 直接到达终点；零高度不启动计时器。
终点明确设置为 height_px，过程中保留曲线原有超调。配置的保存与设置 UI 由宿主负责。

字形缓存按排版行索引，并存储实际轮廓边界。绘制时根据当前变换后的裁剪范围，
先筛选行再筛选字形，保持原绘制顺序；悬停目标使用同一筛选流程，无需重复遍历全文字形。
动画只请求刷新目标旧位置与新位置的并集，并保留背景、边框和抗锯齿余量。
内容、布局、悬停切换等情况仍请求完整刷新。历史隔离快照不随此实现更新。
