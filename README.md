# SDAC · Specification-Driven Dual-Agent Course（双端教学智能体）

> [!IMPORTANT]
> **已装过旧版？一行升级**：`cd ~/sdac && git pull && ./tools/deploy.sh`
> - 专家包自动切到新版本；共享内核无版本机制，直接覆盖
> - **升级后必须新开会话**才会加载新配置（旧会话仍持旧条文与旧显示名）
> - 首次安装见「五、安装」；发版细节见 [`docs/RELEASE.md`](docs/RELEASE.md)

> [!TIP]
> **一句话安装**：把仓库地址和指令一起发到对话框即可——
> https://github.com/juhouh/SDAC 安装智能助教
> https://github.com/juhouh/SDAC 安装智能学伴 

---

## 一、SDAC 是什么

SDAC 是陕西师范大学现代教学技术教育部重点实验室 何聚厚 教授基于“教学智能体即课程”的数智赋能教学理念，开发的双端教学智能体系统。

| 项 | 内容 |
|---|---|
| **英文全称** | Specification-Driven Dual-Agent Course |
| **中文名** | 双端教学智能体 |
| **两端角色** | 教师端 **MTT智能助教**（数智化课程建设与备课专家）｜学生端 **MTT智能学伴**（个性化学习引导专家） |

一句话：**教师端把课程写成"规范"，学生端在规范约束下学习，学习证据回流教师端。**

三个关键词决定了它与"每端各自对话"的做法不同：

- **双端（Dual-Agent）**——教师与学生各有一个智能体壳，服务两个**真人角色**，不是让 AI 扮演教师或同学。
- **规范驱动（Specification-Driven）**——备课产生的是**可执行规范**（学什么、怎么学、怎么评），不是一段提示词。规范一经确定，两端不得各自解释。
- **课程（Course）**——交接物是**课程包 / 备课包**，不是零散文件或链接。

## 二、核心作用

| 作用 | 具体体现 |
|---|---|
| **规范只写一次** | 教师在备课阶段给出 7 模块规范（范围 / 任务 / 评价 / 载体…），学生端只读执行；同一门课多班复用，不重复劳动 |
| **两端各司其职** | 教师端产出课程资产（建课 → 备课 → 发布）；学生端**零生成**——只呈现教师做的学习内容，不在学生机上造内容 |
| **过程可核验** | 学生的学习活动、任务、测评都落成记录；单元结束生成五段式学习报告，回到教师端供教学观察 |
| **个性化不越界** | 学生可配学习路线、交流风格等偏好，但**只写入学生自己的 `profile.md`**，不改教师规范；教师规范优先 |

## 三、适用场景

1. **一名教师、多班多学生的常规课程**——一学期拆成多个学习单元，逐个备课、逐个发布。
2. **师生不同机、需要离线或跨设备传递教学资产**——两端唯一的正式交接物就是课程包 / 备课包，不依赖共同的服务器。
3. **要求"教学目标—学习活动—评价"三者对齐，且过程要留痕**——备课规范与学习证据在结构上一一对应。
4. **同一门课面向不同学情**——教师规范不变，学生在各自偏好下学习。

> 已在高校与中小学课程中实际使用；对学科无限制（文科讲解型、理科步骤型单元均支持）。

## 四、工作模式

<p align="center">
  <img src="docs/figures/workflow.svg" width="880" alt="SDAC 工作模式：教师端建课、备课、发布课程包与备课包；学生端导入后在规范约束下学习并生成学习报告；报告单向回流教师端用于教学观察">
</p>

> 配色含义：**紫**＝教师端动作，**蓝**＝学生端动作，**黄**＝回流到教师端的工作台（仅教学观察，不回流备课）。


**两种包的差别**（学生端只认这两种，别的一概不传）：

| 包 | 粒度 | 产生时机 | 主要内容 |
|---|---|---|---|
| **课程包** | 课程级 | 建课时一次性（备课后可再发布） | manifest + 课程概述 / 学科资源 / 教学逻辑 + 知识库 + 学习日历（备课后含 `specs/`、`lessons/`） |
| **备课包** | 学习单元 | 每次备课按主题创建 | 本次学习范围 / 任务 / 评价 / 规范 + **已生成的学习内容载体** |

发布产物均为自包含 zip（含版本号），学生端导入后即可学习；两端版本相互独立，不要求同号。

## 五、安装

### 5.1 方式 A · 对话框安装（最省事，走仓库）

在任意 WorkBuddy 会话里发送：

```
https://github.com/juhouh/SDAC 安装智能助教
https://github.com/juhouh/SDAC 安装智能学伴

```

若它不主动读仓库，用完整版指令：

```
请按 https://github.com/juhouh/SDAC/raw/main/install/BOOTSTRAP.md 执行：安装智能助教
请按 https://github.com/juhouh/SDAC/raw/main/install/BOOTSTRAP.md 执行：安装智能学伴

```

### 5.2 方式 B · 发布包安装（拿不到仓库时用）

1. 从 [Releases](https://github.com/juhouh/SDAC/releases) 下载 `SDAC-<版本>-<时间戳>.zip`，解压后进入目录。

2. **导入专家包**——WorkBuddy →「专家中心 → 我的专家 → 导入」→ 选择 `teaching-assistant-*.zip` 或 `learning-buddy-*.zip`；

## 六、验证安装

三步，任一不通就按「七、常见问题」排查：

| 步 | 怎么做 | 期望 |
|---|---|---|
| 1 | **新开一个会话** | 专家中心「我的专家」出现「MTT智能助教」或「MTT智能学伴」 |
| 2 | 看内核目录：`ls ~/.workbuddy/skills/` | 教师端有 3 个（`teaching-core` / `learning-activities` / `cc-design`），学生端 2 个 |
| 3 | 仓库方式可跑一致性自检：`~/sdac/tools/verify.py` | 全部为 `✅`；出现 `❌` 说明源码与部署不一致 |

## 七、常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| 装完没看到专家 | 旧会话不会热加载 | **新开会话**再看 |
| 激活报找不到 `teaching-core` | 只装了专家包，没装共享内核 | 补装内核（方式 D 第 1 步，或加 `--force` 重跑安装器） |
| 教师端备课生成学习内容失败 | 缺 `cc-design` | 用 `--role teacher` 重装 |
| 我的指令装成了另一端 | 指令与包必须对应 | 对照「5.1 角色与安装目标」；装错的用 `--force` 重装正确角色 |
| 已经装过，还能再装吗 | 安装器会检测同版本同内容 | 会提示「无需重复安装」；确需覆盖加 `--force` |
| 怎么升级 | 共享内核无版本机制，专家包走版本目录 | `git pull` 后执行 `./tools/deploy.sh`（或重跑安装器） |
| 学生机要不要装教师端 | 不需要 | 学生端只装 `learning-buddy` + 2 个内核 |
| 老师们能共用一台机器吗 | 不建议 | 专家包与注册表是**用户级**配置，同机多用户会互相覆盖 |
| Windows 上怎么办 | 安装器是 bash 脚本 | 用 Git Bash 执行；或走方式 D 手动安装 |
| 学生的数据会传出去吗 | 不会 | 全部落在本机 `~/.workbuddy` 与课程目录；无云端同步 |
| 想卸载 | 安装器不提供 `--uninstall` | 删 `~/.workbuddy/plugins/cache/my-experts/<包>/<版本>` 与 `plugins/marketplaces/my-experts/plugins/<包>`，再从 `installed_plugins.json` 移除对应条目 |

## 八、目录结构

```
sdac/
├── plugins/
│   ├── teaching-assistant/        教师端专家包（course-init / prepare / content-build / content-carrier / publish）
│   └── learning-buddy/            学生端专家包（course-import / learning-chain / learning-platform / report）
├── shared-skills/                 共享内核（两端必装）
│   ├── teaching-core/             课程结构 / 引擎索引 / 权限 / 评价口径
│   ├── learning-activities/       explain / socratic / feynman / scaffold / evaluate
│   └── cc-design/                 学习内容载体设计引擎（仅教师端）
├── install/                       安装器（含对话式自举入口 BOOTSTRAP.md）
├── tools/
│   ├── deploy.sh                  维护者部署（源码 + 生效缓存 + 注册表 + 内核）
│   ├── verify.py                  一致性自检（源 ↔ 部署 ↔ 注册表）
│   ├── package.sh                 三件套打包（含独立分发包）
│   ├── release.sh                 一键发版（预检 → 部署 → 打包 → notes → tag → Release）
│   ├── create-release.sh          无 gh 时用 API 建 Release
│   ├── dist-template/             发布文案模板（changelog / README / 安装说明）
│   └── pre-commit.sh              提交守卫（拦学生数据 / 二进制 / 凭据）
├── docs/
│   ├── CHANGELOG.md               变更记录
│   └── RELEASE.md                 发版流程与 Release 附件清单
├── CONTRIBUTING.md                维护须知（改什么必须同改哪里）
├── LICENSE                        MIT（代码）
└── .gitignore
```

## 九、维护者：改完怎么生效

```bash
./tools/deploy.sh                 # 自用迭代：同版本覆盖生效缓存
./tools/deploy.sh --release       # 对外发布：须先递增 plugin.json 的 version
./tools/deploy.sh --skills-only   # 只同步共享内核
./tools/package.sh ~/sdac/releases # 打包三件套 + 独立分发包
```

部署脚本依次：备份 → 同步 `~/.workbuddy/skills/` → 同步专家包源码 → 写生效缓存并更新 `installed_plugins.json`（旧版本自动打 `.orphaned_at`）→ 跑 `verify.py` 自检。

> ⚠️ **两条纪律**
> 1. **不要在 `~/.workbuddy/**` 里直接改代码**——那是部署产物，改了会与仓库分叉，`verify.py` 会报不一致。
> 2. **不要用客户端「市场更新」去更新本地专家包**——客户端存在 `marketplaceUpdater`，可能覆盖部署产物。

首次 clone 后安装提交守卫（`.git/hooks` 不入库）：

```bash
cp tools/pre-commit.sh .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
```

改代码前请读 [`CONTRIBUTING.md`](CONTRIBUTING.md)：里面有「改角色名 / 显示名要同时改哪些文件」的落点表，漏一处就会在发布物里露出旧名。

## 十、版本与发布

- 版本唯一来源 = `plugins/<包>/.codebuddy-plugin/plugin.json` 的 `version`；
- 两端独立升级，不要求同号；tag 形如 `v<教师端>+v<学生端>`；
- 发版：改版本 → 改 [`tools/dist-template/changelog.md`](tools/dist-template/changelog.md) → `./tools/release.sh`（自动部署、打包、生成 notes、打 tag、建 Release）；
- 变更说明单一事实源 = `changelog.md`，会同时注入发布包的 `BUILD-INFO.txt` 与独立分发包 `README.md`。

## 十一、许可

| 范围 | 许可 | 文件 |
|---|---|---|
| `tools/**`、`plugins/**` 的配置与模板、根目录构建文件 | **MIT** | [`LICENSE`](LICENSE) |
| 教学法与条文文本 `shared-skills/teaching-core/**`（含默认随附的 `learning-activities`、`cc-design`） | **CC BY-NC-SA 4.0** | [`shared-skills/teaching-core/LICENSE`](shared-skills/teaching-core/LICENSE) |

- CC BY-NC-SA 4.0 = 署名 + **非商业性使用** + 相同方式共享；教学与学术研究不受限，商业用途需另行授权。
- 学术引用建议：`双端教学智能体（SDAC：Specification-Driven Dual-Agent Course），何聚厚，陕西师范大学现代教学技术教育部重点实验室，2026。许可：CC BY-NC-SA 4.0。`
