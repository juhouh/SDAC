---
name: sdac-install
description: 按角色安装 SDAC（Specification-Driven Dual-Agent Course）专家包与其所需的共享 Skill。当用户给出 SDAC 的 GitHub 仓库路径或本地仓库路径，并说「安装智能助教」「安装智能学伴」时使用；负责识别指令、执行安装、并按成功/重复/失败三种情形给出明确反馈。角色与安装目标的映射唯一事实源 = install/roles.json。
---

# SDAC 安装向导

> 本文件既是技能定义，也可作为**一次性操作手册**：用户可以直接说
> 「按 `<仓库地址>/install/SKILL.md` 帮我安装智能助教」。

## 一、两条指令与安装目标（严格对应，不得互换）

| 用户指令（规范化后） | 角色 | 安装的专家包 | 共享 Skill |
|---|---|---|---|
| `安装智能助教`（或 `安装 MTT智能助教`、`安装教师端`） | teacher | `teaching-assistant` | `teaching-core` + `learning-activities` + **`cc-design`** |
| `安装智能学伴`（或 `安装 MTT智能学伴`、`安装学生端`） | student | `learning-buddy` | `teaching-core` + `learning-activities`（**不含 `cc-design`**） |

**为什么学生端不装 `cc-design`**：学生端零生成（只呈现教师发布的载体），不需要动画/载体设计引擎；多装一个只会增加体积与后续升级面。
**为什么两端都要 `teaching-core` + `learning-activities`**：内核（课程结构 / 引擎索引 / 权限 / 评价口径）与活动引擎（explain / socratic / feynman / scaffold / evaluate）是两端共用底座，缺任一都会导致专家激活失败。

> 上表内容必须与 `install/roles.json` 一致。**若两者冲突，以 `roles.json` 为准**并提示用户仓库可能需要更新。

## 二、指令识别规则

1. **规范化**（在做任何匹配之前）：
   - 全角转半角、去首尾空白、去句末标点；
   - 去客套前缀：「帮我 / 请 / 麻烦 / 我想 / 现在」；
   - 英文大小写统一（`mtt` → `MTT`）；去掉「MTT」「智能」中间的空白。
2. **精确匹配**：与 `roles.json` 中 `commands` 任一项**全等**即命中。
3. **可容忍的包裹**：规范化后**包含**完整指令词（如「帮我安装智能助教吧」）→ 命中。
4. **必须追问的情形**（不要猜）：
   - 只说了「安装」，未指明角色 → 让用户二选一：`安装智能助教` / `安装智能学伴`；
   - 同时命中两个角色（如「两个都装」）→ 依次执行 teacher、student，并在反馈中分成两段；
   - 指令含「卸载 / 删除 / 移除」→ 转第三节「卸载」。
5. **不得命中**：`安装` 后跟与两个角色无关的词（如「安装 Python」）——原样回答，不进入安装流程。

## 三、执行流程

前提：用户需提供仓库位置（GitHub URL 或本地路径）。未提供时按以下顺序处理：
1. `~/sdac` 已存在 → 直接用；
2. 否则使用**默认地址** `https://github.com/juhouh/SDAC`（用户只说「安装智能助教」即可）；
3. 默认地址不可达（clone 失败 / 404）→ 不要猜，请用户提供新地址。

```bash
# 仓库不存在且用户给的是 URL
git clone --depth 1 <仓库URL> ~/sdac

# 安装（角色由指令映射得到）
~/sdac/install/install.sh --role teacher      # 或 --role student

# 如需同时给用户一份可用 GUI 导入的 zip
~/sdac/install/install.sh --role teacher --zip

# 只预演、不写入
~/sdac/install/install.sh --role teacher --dry-run
```

**不要**在安装时手工拷贝文件或改写 `installed_plugins.json`——一律走 `install.sh`（它含环境检查、备份、按角色选取共享 Skill、注册表更新与失败回滚提示）。

## 四、三种结局的反馈模板

### 1. 安装成功（退出码 0，输出含「安装成功」）

> ✅ **已安装「MTT智能助教」**（数智化课程建设与备课专家）
> - 专家包：`teaching-assistant` v1.5.79
> - 共享 Skill（3 个）：`teaching-core`、`learning-activities`、`cc-design`
> - 备份：`~/.sdac-backups/install-<时间戳>`
> - **下一步：新开一个会话**，在「专家中心 → 我的专家」确认出现「MTT智能助教」。
> - 提示：旧会话不会热加载新配置；如未出现，请重开会话后再看。

（学生端把第 2 条改为「共享 Skill（2 个）：`teaching-core`、`learning-activities`」，并说明不装 `cc-design` 的原因。）

### 2. 重复安装（退出码 0，输出含「无需重复安装」）

> ℹ️ **「MTT智能学伴」已安装且内容一致**（v1.5.54），无需重复安装。
> - 位置：`~/.workbuddy/plugins/cache/my-experts/learning-buddy/1.5.54`
> - 共享 Skill 自检：`teaching-core` ✅ ｜ `learning-activities` ✅
> - 如需覆盖：`./install/install.sh --role student --force`
> - 如需升级：先 `git pull`，再执行同一条安装命令（版本变化时会自动安装新版本并标记旧版本）

若输出中出现「已存在 v<x> 但内容与当前仓库不同」，**不要**直接说“已安装”——应提示内容不一致，建议 `--force` 覆盖或先 `git pull` 对齐版本。

### 3. 安装失败（退出码 1）

按 `install.sh` 的 stderr 关键词给对应处置，不要笼统说“失败了”：

| stderr 关键信息 | 原因 | 反馈与处置 |
|---|---|---|
| `未找到 WorkBuddy 配置目录` | 客户端未安装或从未启动 | 请先安装并启动一次 WorkBuddy，再重试 |
| `仓库内容不完整，缺少：…` | clone 中断 / 只下了部分文件 | 删除目录后重新 `git clone`；或用另一条角色指令确认是否只缺该角色文件 |
| `无法创建目录` / `复制失败` | 权限或磁盘空间 | 检查 `~/.workbuddy` 写权限与剩余空间 |
| `未找到注册表` | WorkBuddy 未生成配置 | 启动客户端一次；或改用 `--zip` 走 GUI 导入 |
| `注册表写入失败` | JSON 被占用/损坏 | 备份已生成，可用 `--zip` 走 GUI 导入作为替代 |

失败时**必须**告知：备份位置（`~/.sdac-backups/install-<时间戳>`）、以及“未做部分写入”或“已写入哪些、如何回滚”。

## 五、卸载

```bash
# 1) 删除生效副本与源码
rm -rf ~/.workbuddy/plugins/cache/my-experts/<包>/<版本>
rm -rf ~/.workbuddy/plugins/marketplaces/my-experts/plugins/<包>
# 2) 从注册表移除对应条目（<包>@my-experts）
# 3) 共享 Skill：仅当另一端不再需要时才删除
#    teaching-core / learning-activities：两端共用，通常保留
#    cc-design：仅教师端使用，卸载教师端后可删
```

卸载后同样需要新开会话生效。

## 六、禁忌（会导致“装错 / 装了不能用”）

- ❌ 把「安装智能助教」装成 `learning-buddy`，或反之（指令与包必须严格对应上表）。
- ❌ 只装专家包、不装共享 Skill —— 激活时直接报找不到 `teaching-core`。
- ❌ 给教师端漏装 `cc-design` —— 备课期生成学习内容载体时会失败。
- ❌ 给用户报“已安装”却不检查共享 Skill 是否齐全。
- ❌ 安装后不说“必须新开会话”，导致用户以为装失败。
