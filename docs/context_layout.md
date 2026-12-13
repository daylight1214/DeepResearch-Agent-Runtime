# 上下文代码目录归位与兼容性验收

本轮将已实现的上下文能力归入最初设计的runtime/context目录。只调整代码归属、导入、打包与说明，不增加预算算法，不改变提示词、去重策略或重试行为，没有新增付费模型调用。

## 1. 为什么现在整理

原设计将工具执行、MCP和上下文按模块划分。前两者已有runtime/tools、runtime/mcp，上下文的两个关联实现仍平铺在包顶层，学习者难以从目录找到模块边界。现在已有实际实现，可以归位，而不是提前创建尚未实现的目录。

当前与二次开发有关的结构为：

```text
src/open_deep_research/
├── deep_researcher.py          # 工作流，使用runtime.context统一入口
├── configuration.py
├── state.py
├── source_policy.py            # 配置/检索/报告共用的来源规则
├── runtime/
│   ├── runtime.py              # ToolRuntime
│   ├── tools/
│   │   ├── models.py
│   │   ├── registry.py
│   │   └── executor.py
│   ├── mcp/
│   │   ├── config.py
│   │   ├── manager.py
│   │   └── adapter.py
│   └── context/
│       ├── __init__.py         # 公共导入入口
│       ├── manager.py          # 只读资料准备、参数/来源保留、精确去重
│       └── strategies.py       # 有界压缩调用、输出检查与重试策略
├── compression_context.py      # 旧路径兼容导出，没有第二份业务实现
└── compression.py              # 旧路径兼容导出，没有第二份业务实现
```

token_counter.py、完整输入预算、Memory、Observability及业务MCP Server尚未实现，本轮不创建空文件。这是原方案的逐步落地，不代表整套规划全部完成。

## 2. 文件映射及调用关系

| 原实现位置 | 当前唯一实现位置 | 职责 |
| --- | --- | --- |
| compression_context.py | runtime/context/manager.py | CompressionContext、prepare_compression_context；只准备资料，不调用模型 |
| compression.py | runtime/context/strategies.py | CompressionModel、CompressionResult、CompressionIncompleteError、compress_with_budget；执行和验证压缩 |

新代码统一使用：

```python
from open_deep_research.runtime.context import (
    CompressionIncompleteError,
    compress_with_budget,
    prepare_compression_context,
)
```

调用链保持：deep_researcher.compress_research → manager准备上下文 → strategies执行与检查压缩 → 返回笔记/来源/计数。SourcePolicy仍在共享位置，Runtime/MCP的业务实现没有变化。

包入口只导出稳定的类与函数，内部协议检测函数留在strategies。manager.py目前是函数式准备入口，没有为了文件名额外添加ContextManager包装类；后续输入预算能力应根据实际需要增加。

## 3. 为什么还保留顶层两个文件

前几轮脚本和外部调用可能使用旧路径，历史pickle对象也可能记录旧模块名。直接删除将造成ImportError或类型引用失效。

兼容文件只重新导出规范实现中的同一对象，不重新定义类、不复制函数体、不增加调用包装。因此旧路径的异常和新路径的异常是同一个类型，旧调用方仍能捕获。历史脚本使用过的内部辅助名称也保留，新的生产代码和当前测试/脚本已改用新入口。

模块位置字符串和源码路径会显示新位置；兼容承诺限于导入、对象身份及已验证的数据引用，不保证依赖旧源码文件内容的外部检查器完全不变。历史实验继续使用自己的快照，未改写旧hash或原始数据。

pyproject.toml的显式packages列表新增open_deep_research.runtime.context。根包仍携带两个旧导出入口，避免“源码模式可用，安装包缺子包或破坏旧导入”。

## 4. 如何验证目录变化没有夹带行为修改

1. 改动前冻结21个源码/配置文件及SHA256，不包含.env，位于logs/context-layout/baseline_source。
2. 比较旧实现与新manager/strategies的完整AST，只忽略模块说明。函数体、默认值、提示词常量和处理分支必须相同。
3. 比较工作流AST，只忽略获准迁移的导入；其余生产文件逐字节核对，pyproject解析后只允许新增一个包声明。收尾发现configuration.py仅补末尾换行，严格字节检查失败；保留失败结果并明确允许这一格式差异，其余仍逐字节相同。
4. 验证新旧导入对象身份、实际旧异常捕获，以及使用真实旧源码生成的CompressionResult pickle可由兼容入口读取。这不代表所有历史LangGraph checkpoint都已迁移验收。
5. 执行完整回归及wheel独立导入，最后重启本地服务加载新路径。

目录归位阶段的最终AST/源码检查已通过：两份业务实现相同、工作流只改导入，configuration.py仅多末尾换行，其余生产文件和项目配置不变。新增兼容测试2项，首批相关测试39项通过；完整回归实际为 **174 passed, 37 warnings in 21.94s**，无失败/跳过。随后用户授权utils职责拆分，最新综合回归177项通过，详见code_structure.md；两阶段证据分别保留，不能再用“当前所有其他文件不变”概括后续改动。

复现命令：

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings --junitxml=logs/context-layout/regression-reproduced.xml
# 依赖本机保存的改动前快照；比较AST与非迁移文件。
.\DeepResearch-Agent-Runtime\Scripts\python.exe logs/context-layout/verify_layout.py --current-root logs/utils-layout/baseline_source --output logs/context-layout/ast-check-reproduced.json
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pip wheel --no-index --no-deps --no-build-isolation --wheel-dir logs/context-layout/wheel-reproduced .
```

本轮不重新运行付费研究对照：目录归位的目标是维护性和兼容性，旧实验的Token、质量与短历史代价结论仍按原作用范围解读，不宣称本次目录重构带来性能提升。

## 5. 证据与后续

- logs/context-layout/ast-check-byte-failed.json：收尾严格字节检查失败，configuration.py末尾换行差异。
- ast-check-final.json：对冻结的目录归位完成态核对，明确列出换行差异；该完成态也作为utils拆分前快照。
- regression.xml：完整回归结果。
- wheel-check.json：规范包/旧入口都存在，文件与源码一致，独立安装布局导入。
- ../utils-layout/server-check.json：后续职责拆分完成后一并重启验收，健康200、未认证助手接口403；认证保持原样。

旧实验、历史测试夹具和用户未提交修改均保留，无推送或分支重置。输入预算与可配置策略仍是后续功能任务；目录归位不改变其未完成状态。
