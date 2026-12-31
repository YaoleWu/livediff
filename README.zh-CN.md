# LiveDiff

**这条 PR 修好了，哪些 Python worker 还在用旧代码？** LiveDiff 从两个 Git 版本找出变更的函数，逐一比对每个 worker 在采样时绑定的实现。即使同一进程里一半是新版、一半是旧版，也能分别列出。

[English](README.md) · [SGLang 真实补丁](docs/sglang.md) · [证据边界](docs/evidence.md) · [验证记录](docs/validation.md)

在项目根目录，用 CPython 3.11+ 和 Git 2.28+ 运行。无需安装依赖、注册或联网。

```sh
python3 -m livediff demo --export run
```

打开 **`run/rollout.html`**，展开 worker-2 查看两个函数的版本、采样时间和指纹。每次导出请使用新目录。只想看终端结果时，去掉 `--export run`。

![五个真实 worker 中，一个全旧，一个新旧混用，一个全新，两个缺少证据](docs/rollout.png)

## 为什么只查一个函数会漏掉问题

演示先启动两个 worker，随后原地覆盖缓存策略和计费规则两个文件，再启动三个 worker。覆盖后，前三个 worker 处理同样的 2,048 个 token。它们看到的缓存策略文件内容完全相同。

| Worker | 缓存策略 | 计费规则 | 是否复用 | 计费 token |
| --- | --- | --- | --- | ---: |
| worker-1 | 旧 | 旧 | 是 | 1,024 |
| worker-2 | 新 | 旧 | 否 | 1,024 |
| worker-3 | 新 | 新 | 否 | 0 |

worker-2 先导入了旧计费模块，直到处理请求才导入新的缓存模块。只查缓存策略，它就会被当成已经更新。worker-4 没有导入目标模块，worker-5 没提供快照。**5 个 worker、2 个函数，10 项检查里能确认 6 项，不能确认全量生效。**

工具从本地 Git 读取两个版本，编译但不执行候选模块，再比对内存中当前绑定的函数，包括常量类型和嵌套代码。业务返回值只用于验证演示，不参与判定。对照函数只改了全局阈值，虽然行为不同，但函数体相同。单函数检查返回 `ambiguous`，整条补丁的报告会列出需要另行核对的模块级变更。

## 在所有测试进程退出后复查

```sh
python3 -m livediff check --plan run/plan.json --expected run/expected.json \
  --snapshots run/rollout-snapshots.json --json
```

`summary.workers_with_before` 列出仍有旧函数的 worker，`summary.unresolved_workers` 列出仍有检查项不能判断的 worker。两份名单可以重叠。将 `--json` 换为 `--html` 可输出独立网页，省略则输出终端表格。

## 核对自己的 PR

**1. 准备候选。** 选择实际合入提交和对应的父提交，使用与 worker 相同的 CPython 完整版本和优化级别。以下示例将 `src/service/cache.py` 映射为 `service.cache`。

```sh
python3 -m livediff plan HEAD^ HEAD --repo ../service --source-root src > plan.json
```

核对模块名与实际部署是否一致。新增、删除、全局值、函数默认参数及导入目录之外的变更都可能进入 `review`，需要单独判断。

**2. 提供独立名单和自愿快照。** 把含进程代次的实例 ID 组成 JSON 数组，存入 `expected.json`。通过已有且获授权的进程内诊断入口，将上一步的 JSON 解析为字典 `plan`，在各 worker 内采集。

```python
from livediff import snapshot_plan

records = snapshot_plan("pod-7/worker-2/start-84", plan)
```

将各 worker 返回的列表拼成一个扁平 JSON 数组，存入 `samples.json`。未回应的 worker 仍留在名单里。新开的 Python 解释器只能看到它自身。

**3. 检查。** 以下示例设定了 60 秒时效限制，过期快照和时间戳在未来的快照均无法通过。复查历史记录时可省略这一限制。

```sh
python3 -m livediff check --plan plan.json --expected expected.json \
  --snapshots samples.json --max-age-seconds 60 --require-after
```

启用 `--require-after` 后，只要有旧版、混用、缺证、名单不一致、待复核变更或没有可比函数，命令就返回 1。输入无效返回 2。即使所有目标函数都匹配新版，也不能证明旧引用、执行中的栈帧、默认参数、闭包值或原生算子已经变化，更不能证明具体请求走过修复分支。

## 不改代码、不重启能做到吗

已有获授权的进程内诊断入口时，可在运行中的 worker 获取快照。没有预埋入口时，目前只提供独立实验。CPython 3.14+ 可运行 `python3 -m livediff demo --remote`，通过官方调试接口请求自建子进程执行固定采集逻辑。它会产生开销，不能指定外部 PID 或任意脚本。

旧版单目标实验在 Linux 的 [CPython 3.14](https://github.com/YaoleWu/livediff/actions/runs/52951463908/job/163941895007) 和 [3.15](https://github.com/YaoleWu/livediff/actions/runs/52951463908/job/163941894761) 上通过。macOS 测试机拒绝了第一次跨进程请求，工具停止尝试并报告 0/5。默认演示由 worker 自愿提供快照。工具不扫描进程，不重启服务，不做热更新。

## 给 Agent 使用

运行 `python3 -m livediff mcp --repo ../service`。本地 MCP 服务提供整条补丁的 `plan_rollout`、`check_rollout`，也保留单文件和单函数的 `discover_changes`、`prepare_patch`、`check_workers`。可直接使用[项目内的 Codex Skill](.agents/skills/livediff/SKILL.md) 配合 CLI。
