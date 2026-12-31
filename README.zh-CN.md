# LiveDiff

**这条 PR 修好了，哪些 Python worker 还在用旧函数？** LiveDiff 从本地 Git 编译修复前后的函数，将它们和每个 worker 在采样时绑定的函数逐一比对，同时列出无法判断的实例和原因。

[English](README.md) · [SGLang 真实补丁](docs/sglang.md) · [证据边界](docs/evidence.md) · [验证记录](docs/validation.md)

需要 CPython 3.11+ 和 Git 2.28+。克隆后即可离线运行，无需安装依赖或登录账号。

```sh
git clone https://github.com/YaoleWu/livediff.git
cd livediff
python3 -m livediff demo
```

![5 个真实 worker，其中 1 个匹配旧版、2 个匹配新版、2 个无法判断](docs/demo.svg)

## 为什么看磁盘会误判

演示先启动一个 worker，让它导入阈值为 1,024 个 token 的函数。随后把同一路径上的文件覆盖成阈值为 4,096 的版本，再启动另外四个 worker。三个实际处理请求的进程都读到了相同的磁盘文件。输入同样的 2,048 个 token，第一个仍返回 `True`，另两个返回 `False`。

| Worker | 比对结果 | 依据 |
| --- | --- | --- |
| worker-1 | 旧版 | 当前绑定函数里的嵌套代码仅匹配修复前版本 |
| worker-2、worker-3 | 新版 | 仅匹配修复后版本 |
| worker-4 | 未观察到 | 还没有导入目标模块 |
| worker-5 | 未观察到 | 没有提供快照 |

**可比对 3/5，不能确认全量生效。** 另一个对照函数把阈值放在全局变量中。即使新旧 worker 的返回值不同，两个候选的函数体仍然相同，因此 3 个都返回 `ambiguous`。业务返回值只用于验证演示，不参与指纹比对。

## 导出后离线复查

```sh
python3 -m livediff demo --export run
python3 -m livediff check --patch run/patch.json \
  --expected run/expected.json --snapshots run/snapshots.json --json
```

导出目录必须是新目录。复查全局变量对照时，将两个文件名换为 `control-patch.json` 和 `control-snapshots.json`。加上 `--require-after` 后，只要未能确认所有预期 worker 都只匹配新版，或出现名单之外的实例，命令就会返回 1。输入无效返回 2。

## 核对自己的补丁

只知道文件名时，可以先找出两个版本之间函数体发生变化的方法。它会读取 Git 中的源码，不导入业务模块。

```sh
python3 -m livediff discover HEAD^ HEAD --repo ../service --path src/service/cache.py
```

输出会单列跳过、新增和删除的定义。全局值和默认参数变化可能不会改变函数体的指纹。[用真实的 SGLang 补丁试一下](docs/sglang.md)。

先确认实际合入提交和对应的父提交。每次核对一个函数，使用与 worker 相同的 CPython 完整版本和优化级别。以下路径与函数名需换成目标项目的实际值。

```sh
python3 -m livediff prepare HEAD^ HEAD --repo ../service \
  --path src/service/cache.py --target service.cache:Cache.can_reuse > patch.json
```

准备独立的 worker 名单 `expected.json`，内容是包含实例代次的 ID 数组。通过已获授权的进程内诊断入口，在每个 worker 内自愿采集快照。

```python
from livediff import snapshot

record = snapshot("pod-7/worker-2/start-84", "service.cache", "Cache.can_reuse")
```

把同一时间窗口内返回的记录组成 JSON 数组，保存为 `snapshots.json`。没有回应的 worker 仍须列在名单里。单独启动一个 Python 解释器只能看到它自身。

```sh
python3 -m livediff check --patch patch.json --expected expected.json \
  --snapshots snapshots.json --require-after
```

`before` 和 `after` 分别表示仅匹配旧版和新版，`other` 表示两个都不匹配，`ambiguous` 表示两者都匹配，`unobserved` 表示证据缺失或无法比较。工具只检查采样时的当前绑定。旧引用、执行中的栈帧、默认参数、闭包值、全局状态和原生算子都可能影响结果。它不能据此证明整条 PR 已生效，或某次请求确实走过修复分支。

## 不改业务代码、不重启能做到吗

已有授权诊断入口时，可以在运行中的 worker 采集快照。没有预埋入口时，首版仅提供独立实验。CPython 3.14 及以上可运行 `python3 -m livediff demo --remote`，通过官方调试接口请求自建子进程执行固定采集逻辑。模式有开销，不能指定外部 PID 或任意脚本。

**Linux 的 [CPython 3.14.11](https://github.com/YaoleWu/livediff/actions/runs/52951463908/job/163941895007) 和 [3.15.3](https://github.com/YaoleWu/livediff/actions/runs/52951463908/job/163941894761) 已通过该实验。** 五个测试进程启动后才提供采集逻辑，未重启进程。两次都找到 1 个旧版、2 个新版，另有 2 个无法确认。macOS 测试机拒绝了第一次跨进程请求，工具停止尝试并报告 0/5。默认演示由 worker 自愿交回快照。

## 给 Agent 使用

在仓库根目录运行 `python3 -m livediff mcp --repo ../service`，通过标准输入输出提供 `discover_changes`、`prepare_patch` 和 `check_workers`。也可以使用[项目内的 Codex Skill](.agents/skills/livediff/SKILL.md) 配合 CLI。两种方式都需要可信的实例名单和快照。
