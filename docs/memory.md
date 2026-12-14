# Memory Manager 核心版

本轮解决跨研究任务缺少历史资料复用的问题：任务A的成功报告可保存为记忆，任务B使用全新输入时，仍能检索同一用户的相关记录并提供给Supervisor。核心目标达到后收口，不增加向量数据库、额外摘要模型或复杂记忆分层。

## 1. 原有能力与本次改动

原`notes/raw_notes`是图运行状态。LangGraph本身提供checkpoint与Store，项目已有MCP令牌Store及认证命名空间；这些不是已实现的研究记忆检索。本轮保留它们，使用标准库SQLite提供小规模本地持久化，没有重写checkpoint，也没有实现BaseStore的整套通用接口。

| 实现位置 | 职责 |
| --- | --- |
| `runtime/memory/models.py` | ResearchMemory记录ID、所属用户、主题、报告节选、历史来源及UTC时间；定义安全存储错误 |
| `runtime/memory/store.py` | SQLite保存、按用户列出最近记录、按用户删除；事务提交/回滚并显式关闭连接 |
| `runtime/memory/manager.py` | 幂等保存、简单主题匹配、选择最多两条记录、解析工作流身份、构建历史参考文本 |
| `configuration.py`、`state.py` | memory_enabled开关及读写状态/记录ID |
| `deep_researcher.py` | write_research_brief读取并注入，final_report_generation成功校验后保存 |

调用链：

```text
任务A → 生成报告 → 通过原节点校验 → 保存报告节选及历史来源
                                                   ↓ SQLite
任务B → 生成当前研究简述 → 按当前用户检索相关主题 → 历史参考交给Supervisor
      → 原研究流程继续 → 本次来源账本独立建立 → 成功报告再保存
```

保存内容是最多2000字符的报告节选、最多1000字符的主题，不额外调用LLM生成摘要。同一用户、同一内容重复保存不会增加行。主题检索使用英文关键词和中文二字片段，去掉少量通用词，按查询词覆盖率至少1/4选最多两条；只搜索该用户最近100条。这是可解释的词面匹配，不保证同义改写和所有主题都检索准确。

历史报告可能过时或有误，**通过报告节点的格式/引用校验不等于事实已经核实**。注入内容标为历史参考、记录时间及历史来源，当前用户要求优先；不创建成功ToolMessage，不把历史URL直接加入本次source_urls。现有来源硬约束仍要求当前证据，记忆不能用于凑本次检索引用数。

## 2. 身份、持久化与失败行为

- API模式从服务端注入的`langgraph_auth_user_id`确定用户。已安装的LangGraph API将其列为HTTP请求不可设置的保留字段；不使用客户端metadata.owner或user_id选记忆空间。纯Python调用方需自行保证配置可信。
- 本地单用户脚本可显式设置环境变量`MEMORY_LOCAL_USER_ID`。认证身份优先于本地回退；多用户部署不要设置共享回退身份。
- 数据库路径只读进程环境`MEMORY_DB_PATH`，不能由HTTP请求配置覆盖。默认`.research_memory/research.sqlite3`，已加入Git忽略；自定义路径也需自行排除提交。
- 关闭记忆或身份缺失时不访问数据库，返回disabled/missing_identity。数据库不可用时继续原研究，返回unavailable；不伪造保存ID或检索命中。
- 报告为空、被引用/完整性校验拒绝或模型报错时不保存。数据库操作移到线程，使用参数绑定和按用户限定的SQL；每次操作显式关闭连接。线程操作取消后可能仍执行完毕，未实现分布式事务。

常用状态：memory_read_status为disabled/missing_identity/no_match/hit/unavailable；memory_write_status为not_attempted/disabled/missing_identity/saved/unavailable。memory_retrieved_ids和memory_saved_id供验收，不复制资料正文到这些状态字段。

## 3. 核心实验与验收

基线：本轮前实际工作区包含上轮未提交的上下文改动，冻结31份源码/配置文件于`logs/memory-core/baseline_source`，并记录哈希；不能只用HEAD b4df4d9代表该工作区。原192项回归通过。

前后实验运行真实编译主图、真实SQLite，模型回复用固定替身，无网络费用。两组仅切换memory_enabled：各自先完成任务A，再以新输入/不同thread_id运行相关任务B、其他用户任务C和无关任务D，共8次图运行。

| 核心检查 | 关闭记忆 | 开启记忆 |
| --- | --- | --- |
| 任务A报告持久化 | 否 | 是 |
| 任务B相关记忆数 | 0 | 1 |
| 历史参考进入实际Supervisor输入 | 否 | 是 |
| 另一用户读到A的记忆 | 0 | 0 |
| 无关主题注入A的记忆 | 0 | 0 |
| 重新打开存储后可读 | 无记录 | 可读 |
| 历史URL混入本次来源账本 | 无 | 无 |

这证明新增跨研究资料复用能力，不证明固定模型的报告质量提升。无关/相关判断只是预设案例，不是通用语义检索准确率。另有测试启动独立Python进程读取前一进程写入的文件，验证真实进程间持久化；没有把“重新创建对象”冒充进程重启。

新增12项测试：正常读写与主图接入、独立进程读取、不同用户隔离、无关主题、重复写入、中文匹配、节选上限、删除权限/连接释放、身份来源、关闭/身份缺失、存储故障、失败报告不保存。完整回归 **204 passed, 37 warnings in 26.06s**；其中部分场景在同一测试中组合断言，不以测试数量衡量功能复杂度。

wheel显式声明memory子包，解包后独立导入、图加载及SQLite往返读写通过，无.env或数据库。服务健康/认证边界检查另存server-check.json；未重新做浏览器登录或认证HTTP记忆读写验收，不能将数据层隔离测试说成完整多租户安全认证。

## 4. 启用、演示和复现

本地`.env`没有改写，记忆默认关闭。认证服务启用：

```dotenv
MEMORY_ENABLED=true
MEMORY_DB_PATH=.research_memory/research.sqlite3
```

纯本地单用户脚本另设置：

```dotenv
MEMORY_LOCAL_USER_ID=local-learner
```

修改环境后重启服务。只有记忆开启、具备身份且研究成功，才产生持久化记录；首次相关任务没有历史命中是正常情况。

不收费演示：

```powershell
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/run_memory_demo.py
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit/test_memory.py tests/integration/test_memory_workflow.py -q --disable-warnings
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings
```

演示使用临时数据库并清理，默认不写正式记忆库。加`--output`可保存结果，已存在的结果拒绝覆盖。本机证据在`logs/memory-core/comparison.json`、baseline/targeted/regression XML、wheel-check.json及最终审计；这些日志不随代码自动提交。

建议阅读顺序：先看manager的remember/recall，再看store的SQL用户条件和连接释放，最后跟随工作流两个接入点。可在面试中解释：会话状态与跨任务记忆不同；记忆注入不等于新证据；持久化、用户隔离和故障降级可以通过小实现完成。

目前核心版已达到本轮目标。没有实现向量检索、自动过期、记忆事实纠错或全局访问管理，也不宣称减少搜索、Token或耗时；后续仅遇实际需求再扩展。
