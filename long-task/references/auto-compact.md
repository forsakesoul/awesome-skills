# 自动压缩与恢复

只处理当前会话。保存 checkpoint 后单次执行原生 `/compact`，完成后恢复原角色和原任务状态；模型选择由用户处理，恢复包中的旧模型名只作历史，不据此修改当前模型或推理等级。同一会话后续切换模型时仍可读该恢复包；新建/清空会话需要明确加载包，不能承诺自动继承。

## 运行条件

自动控制适用于 Herdr 或 Rex 中的 Codex CLI、Claude Code、Pi 和 agy（Antigravity CLI）交互会话，需要 `python3` 和可确认的原生 session。只控制调用者自己的 pane 或 block，沿用继承的本机/服务器环境；不查找焦点窗口，不选择其他 Agent，不重启或改启动模式。

- **Herdr**：可用的 `herdr` CLI、`HERDR_ENV=1` 和 `HERDR_PANE_ID`。Herdr 运行在 Rex 终端里时以 Herdr 为准。
- **Rex**：`REX_BLOCK` 必须与 `rex whoami` 读回的 block 一致；`rex` 依次取 `REX_BIN_DIR`、`PATH`、Rex for Mac 的默认安装位置，且从不自动拉起 Rex server。Rex 不提供 agent session，按上报状态（OSC 7501）的进程反查：Claude 读 `sessions/<pid>.json`，Pi 读 Rex 记录的恢复命令，Codex 与 agy 读进程打开的会话文件，只有一个候选时才算确认。Codex 需以 `--no-daemon` 启动，否则会话文件不在该进程上，按无法确认 session 处理（Nakama 启动的成员已带此参数）。

桌面独立会话、未识别引擎或无可靠原生完成证据时，保存 checkpoint 并说明自动控制不可用，提供用户手动原生压缩的恢复入口；不把普通总结叫作压缩成功。

## 授权来源

用户在当前会话明确要求压缩；或 Nakama 编组中的 Owner、Advisor 按其协议，在 `nakama status` 显示本角色 `OVER` 且 `auto_compact=enabled`、满足安全停点条件时触发。两种来源走同一流程，恢复包同样不授予新权限。

## 与投递方的互斥

`start` 在 `compactions/input/<D>.lock` 上持有 flock 时才创建压缩锁 `compactions/locks/<D>/`，`D` 为 `json.dumps({pane_id, terminal_id, session}, sort_keys=True)` 的 sha256。Nakama 投递前在同一把锁内检查压缩锁，所以"开始压缩"与"提交 prompt"不会交错；锁文件不删除，持有者退出时由内核释放。输入锁被占用超过 10 秒时 `start` 报 `input lock busy` 并且不建压缩锁，稍后重试即可。`compact.py contract` 输出契约版本与支持的引擎列表和宿主列表（`{"input_lock": 1, "agents": ["claude", "codex", "pi", "agy"], "hosts": ["herdr", "rex"]}`），供调用方确认已安装的版本支持互斥及对应引擎和宿主。Rex 下 `pane_id` 是 block ID，`terminal_id` 是 `pid:<block 顶层进程 pid>`。修改锁路径、摘要或语义须与 Nakama 同步。

## Nakama 自动压缩的安装要求

Nakama 只执行可信安装里的 `contract`，并且要求成员引擎能加载到的每一份 long-task 都可信；否则 `auto_compact` 显示 disabled，原因写在括号里。

- **安装位置**：装在用户级目录。Claude Code 用 `~/.claude/skills`（随 `CLAUDE_CONFIG_DIR` 变化），Codex 用 `~/.codex/skills`（随 `CODEX_HOME`）或 `~/.agents/skills`，agy 用 `~/.gemini/config/skills` 或 `~/.agents/skills`。也可以用 `NAKAMA_LONG_TASK_DIR` 指定一份。用 `skills` 安装时要加 `-g`。
- **副本**：项目目录（启动目录到 Git 根）、插件或引擎配置声明的目录里，只要还有一份 long-task，就判为 `long_task_untrusted_copy`，即使内容和用户级安装完全相同。删掉项目内的副本即可恢复。
- **无法确认的来源**：来源目录读不到，或引擎配置里有 Nakama 不解析的 Skill 来源（如 agy 的 `skills.json`）时，判为 `long_task_coverage_unproven`。
- **`agents` 字段**：必须是字符串数组。缺少该字段时按旧版处理；为 `null` 或其他值时视为不支持任何引擎，判为 `long_task_no_engine`。
- **`hosts` 字段**：缺少时按只支持 Herdr 的旧版处理；编组所在宿主不在列表中时判为 `long_task_no_host`（例如 Rex 编组遇到旧版安装）。
- **contract 执行**：Nakama 以 `python3 -I` 运行，限时 5 秒。以退出码 2 结束按不支持 `contract` 的旧版处理；超时、其他失败或输出不是 JSON 时判为 `long_task_contract_failed`。
- **不在判定范围内**：会话中 `/add-dir`、启动参数临时加入的 Skill 目录。

`nakama status` 会在 Owner、Advisor 行下方用 `long_task=` 列出找到的全部安装；导致拒绝的那份标有 `(untrusted)` 或 `(unproven)`。

## 执行

1. 先收束本角色工具和写入，确认没有尚在运行的命令/子任务。读取当前有效职责、交接、最新消息和取消记录，按[checkpoint 模板](checkpoint.md)整理最小恢复内容。保留角色、任务编号、角色实例、有效交接版本、原执行请求、消息计数和待回报状态；没有的写不适用，不编造。Owner / Advisor 的只读职责、Worker 的唯一 writer、已获授权和未执行验收必须保留。不要复制初始化等待指令或整段历史日志。
2. 在私有临时目录写入一个 UTF-8 JSON capsule，目录 0700、文件 0600，内容不含凭据、Cookie、Token、可重放链接或原始会话全文。自动流程会将它复制到 `${XDG_STATE_HOME:-~/.local/state}/long-task/compactions/<id>/`，不写项目文件，也不启用原始备份 hook。

```json
{
  "task_id": "当前业务任务编号，单代理任务使用已有标识",
  "role": "owner",
  "instance": "当前角色实例，单代理写 standalone",
  "resume_mode": "wait",
  "context": "按 checkpoint 模板整理的 Markdown：职责、当前任务、有效交接和授权、进度/证据、待回报与控制状态、取消记录、下一步及继续/停止条件。"
}
```

`role` 取 `owner|advisor|worker|standalone`。`resume_mode` 取 `continue|wait|blocked`：原本待命或等回报的角色用 wait，阻塞/等待裁决的角色用 blocked；continue 仅用于原本可继续且已获授权的任务。已有 PAUSED/BLOCKED 请求仍须遵守原恢复授权，不以压缩包代替 Owner 裁决。

3. 从当前工作目录运行（脚本路径相对本 Skill 根目录）：

```bash
python3 <skill-dir>/scripts/compact.py start --capsule <私有 capsule.json>
```

脚本从调用者身份解析正确 session；自定义会话目录无法唯一解析时，核对该原生 session 的路径后加 `--transcript <绝对 JSONL 路径>`，不挑最新文件猜身份。该命令只安排后台控制器，成功返回 `request` 和唯一 `ready_marker`，尚未压缩。原始临时 capsule 可在复制成功后删除。

宿主报告的会话目录与命令所在目录可以不同（例如会话进入了 git worktree）。`request.json` 分别记录：`cwd` 是启动时宿主报告的目录，只用于检查压缩期间它有没有变化；`work_cwd` 是命令所在目录，`git` 快照取自它。

4. 本轮最终回复说明“已保存，正在安排原生压缩”，末行逐字输出返回的 `ready_marker` 并结束本轮，不继续工具调用、不在本轮等待自己压缩。压缩期间不要给同一会话发送新任务；控制器看到新用户消息、身份/CWD 漂移、未知/阻塞状态会停止。
5. 控制器等本次 final 标记和可交互空闲状态；只投递一次 `/compact`，等待正确 session 中本次新鲜的原生完成记录后，再投递一次恢复指令。准备期间已产生新鲜原生压缩证据时复用，不重复压缩。不调用新模型进程，不使用 `/clear`，不重建会话。

## 收到 LONG_TASK_RESTORE

读取消息中指定的 capsule 和 request 元数据，核对仍是原 pane/session/角色实例，恢复完整职责及当前有效任务，逐项核对实时分支、HEAD、已有修改、最新交接/消息/取消记录。checkpoint 是历史证据，变化先核验。任务已取消、请求过期或授权不足时保持停写，不复活请求或重派旧业务。

先向用户报告已恢复的角色、任务和状态。wait 保持待命，blocked 保留阻塞；continue 通过上述核对且原授权有效后继续。沿用原请求号、角色实例和待回报清单，不重新初始化、不归零、不再次调用压缩分支。

## 失败与证据边界

初次返回的 `request/state.json` 与 `controller.log` 是本次状态入口。`restore_sent` 只表示恢复消息已投递，实际恢复须由接收角色读包并核对；`blocked` 保留阶段和错误，不能报告成功。锁是否保留取决于控制器有没有尝试过提交（`/compact` 或恢复指令），与停在哪个阶段无关，`state.json` 的 `lock_released` 记录结果：

- **从未尝试提交**（等待就绪超时、新用户输入、身份或 CWD 漂移、恢复包被改、提交前输入框被占用，以及复用已有原生压缩后、恢复指令提交前失败）：`blocked` 写入成功后自动放锁（`lock_released: true`）。放锁不等于压缩成功，角色仍须补设巡检并核对实际状态。恢复包仍在 request 目录；若原生压缩已发生，不会收到恢复消息，被唤醒后先读它恢复。
- **已尝试提交**（含投递报错或结果不明）、`blocked` 状态写不进去、控制器崩溃或放锁失败：保留锁和完整包，不自动重试或删除锁；先核对原生会话实际结果，再决定后续操作并人工核销。

完成依据为当前原生 session 中的新增记录：Codex rollout 的 `compacted`、Claude 的 `system/compact_boundary`、Pi 的 `compaction`、agy 的 `CHECKPOINT`（以 `(step_index, created_at)` 去重）。仅投递成功、idle、文件变大或出现旧屏幕文案都不算完成。记录格式变化时停止并报告，不猜测兼容。

Herdr 的部分引擎不返回 `interactive_ready`；缺少该字段时仍须同时满足本次原生结束/压缩证据、同一身份和 `idle/done` 状态。字段存在但不是 `true` 时继续阻断。`state.json` 的 observation 记录实际状态、该可选字段和结束标记是否已识别，便于定位等待超时。

投递压缩和恢复前都会检查当前 pane 的可见输入框。有草稿、视口停在历史记录或无法识别输入框时等待；Rex 抓取的是终端底部一屏，与客户端视口位置无关，投递用粘贴事件加回车。超时后是否放锁按“失败与证据边界”判断；锁仍在时，先检查请求的 state.json、控制器是否已退出和原生会话的压缩及恢复记录，再次 start 会列出同锁的候选请求供核对。

状态复核和 CLI 投递是分开的操作，发送前会再查一次，但无法原子排除恰在投递瞬间到达的输入；自动流程期间应让当前会话独占输入。恢复角色仍须核对最新消息和取消状态，不能因收到恢复包就忽略新指令。

## Codex 大日志回归测试

在仓库根目录运行 `python3 -m unittest discover -s tests -p test_long_task_compact.py -k large_codex`。测试只使用临时会话和合成日志，不操作当前终端。

- 单条压缩记录超过 2 MiB 时，只发送一次压缩和一次恢复，恢复送达后释放锁。
- 本次自动压缩后又追加大记录，仍复用本次证据。请求开始前的大记录即使时间戳偏快，也不能代替新证据。
- JSON 行在 UTF-8 字符中间分段写入时，等整条记录可解析后才采信。
- 压缩指令发出前或发出后有新用户输入，即使后续大记录把它挤出日志尾部，也要停止自动恢复。已发出压缩指令后若日志缩短至本次起点之前，同样停止并保留锁，交人工核对。
