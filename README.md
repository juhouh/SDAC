# SDAC · Specification-Driven Dual-Agent Course（双端教学智能体）

> [!IMPORTANT]
> **已装过旧版？一行升级**：`cd ~/sdac && git pull && ./tools/deploy.sh`
> - 专家包自动切到新版本；共享内核无版本机制，直接覆盖
> - **升级后必须新开会话**才会加载新配置（旧会话仍持旧条文与旧显示名）
> - 首次安装见下文「三、使用者：按角色安装」；发版细节见 [`docs/RELEASE.md`](docs/RELEASE.md)

> [!TIP]
> **一句话安装（对话框直接装）**：把仓库地址发出来，后面跟一句指令即可——
> `https://github.com/juhouh/SDAC 安装智能助教` 或 `… 安装智能学伴`
> 智能体若不知如何执行，让它读 [`install/BOOTSTRAP.md`](install/BOOTSTRAP.md)（自举入口，可机械执行）。
> 可直接粘贴的完整版：`请按 https://github.com/juhouh/SDAC/raw/main/install/BOOTSTRAP.md 执行：安装智能助教`

> 双端教学智能体系统：**教师端**（MTT智能助教）定义课程规范与学习内容并发布课程包/备课包；**学生端**（MTT智能学伴）在规范约束下学习并产出可核验证据；证据单向回流教师端。
> 本仓库是**唯一源码目录**——修改只在此进行，部署与打包均通过 `tools/` 下的脚本完成。
>
> 远端仓库名 **`SDAC`**（本地目录名任意，本文示例用 `~/sdac`）。

```bash
git clone https://github.com/juhouh/SDAC.git ~/sdac
cd ~/sdac && ./tools/verify.py      # 可选：检查与本地 WorkBuddy 的一致性
```

## 一、目录结构

```
sdac/
├── plugins/
│   ├── teaching-assistant/        教师端专家包（建课 / 备课 / 发布）
│   └── learning-buddy/            学生端专家包（导入 / 学习 / 报告）
├── shared-skills/                 共享内核（两端必装）
│   ├── teaching-core/             课程结构 / 引擎索引 / 权限 / 评价口径
│   ├── learning-activities/       explain / socratic / feynman / scaffold / evaluate
│   └── cc-design/                 讲解与动画载体设计引擎
├── tools/
│   ├── deploy.sh                  部署到本机 WorkBuddy（源码 + 生效缓存 + 注册表 + 内核）
│   ├── verify.py                  一致性自检（源 ↔ 部署 ↔ 注册表）
│   ├── package.sh                 三件套打包（含独立分发包）
│   ├── release.sh                 一键发版（预检 → 部署 → 打包 → notes → tag）
│   ├── dist-template/             发布文案模板（changelog / README / 安装说明）
│   └── pre-commit.sh              提交守卫（拦学生数据 / 二进制 / 凭据）
├── docs/
│   ├── CHANGELOG.md               变更记录
│   └── RELEASE.md                 发版流程与 Release 附件清单
├── CONTRIBUTING.md                维护须知（改什么必须同改哪里）
├── LICENSE                        MIT（代码）
└── .gitignore
```

> 发版见 [`docs/RELEASE.md`](docs/RELEASE.md)；改代码前先读 [`CONTRIBUTING.md`](CONTRIBUTING.md)
> （里面是「改角色名/显示名要同时改哪些文件」的落点表——漏一处就会在发布物里露旧名）。

## 二、维护者：改完怎么生效

```bash
# 自用迭代（同版本覆盖生效缓存）
./tools/deploy.sh

# 对外发布（须先递增 plugins/<包>/.codebuddy-plugin/plugin.json 的 version；
#          目标版本目录已存在会直接拒绝，防覆盖已发布版本）
./tools/deploy.sh --release

# 只同步共享内核
./tools/deploy.sh --skills-only

# 打包三件套 + 独立分发包 → ~/sdac/releases/
./tools/package.sh ~/sdac/releases
```

部署脚本会做四件事：备份 → 同步 `~/.workbuddy/skills/` → 同步专家包源码 → 写生效缓存并更新 `installed_plugins.json` 的 `installPath`（旧版本自动打 `.orphaned_at`）→ 跑 `verify.py` 自检。

> ⚠️ **两条纪律**
> 1. **不要在 `~/.workbuddy/**` 里直接改代码**——那是部署产物，改了会与仓库分叉，`verify.py` 会报不一致。
> 2. **不要用客户端「市场更新」去更新本地专家包**——客户端存在 `marketplaceUpdater`，可能覆盖部署产物。

**首次 clone 后**（`.git/hooks` 不入库，需各自安装）：

```bash
cp tools/pre-commit.sh .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
```

**生效条件**：新开一个会话。已开会话持有旧配置，不会热加载。

## 三、安装

> **两条路径**：① 有 GitHub 访问 → 用仓库装（方式一/二）；② 拿不到仓库（或想离线分发）→ 用发布包（方式三）。
> 共享 Skill 是两端共用的底座，**同机两个角色时只需装一次**。

### 方式一 · 对话框直接装（推荐，走仓库）

**用法**：在任意 WorkBuddy 会话里，把仓库地址和指令一起发出去。

```
https://github.com/juhouh/SDAC 安装智能助教
https://github.com/juhouh/SDAC 安装智能学伴
```

智能体据此执行：解析地址 → 取得仓库（`git clone --depth 1`）→ 识别角色 → 调用 `install.sh` → 回报结果。
执行协议见 [`install/BOOTSTRAP.md`](install/BOOTSTRAP.md)（给智能体读的机械步骤，含 Windows 分支与禁止事项）。

| 你说 | 装什么 |
|---|---|
| **安装智能助教** | 教师端 `teaching-assistant` + `teaching-core` + `learning-activities` + **`cc-design`** |
| **安装智能学伴** | 学生端 `learning-buddy` + `teaching-core` + `learning-activities`（**不装 `cc-design`**） |

两条指令的识别规则、必须追问的情形、以及「成功 / 重复安装 / 失败」三种反馈模板见 [`install/SKILL.md`](install/SKILL.md)；
角色与安装目标的映射唯一事实源是 [`install/roles.json`](install/roles.json)。

> 学生端不装 `cc-design` 的原因：学生端零生成（只呈现教师发布的载体），不需要动画/载体设计引擎。
> 若你的智能体没有终端权限，它会提示改用方式二。

### 方式二 · 命令行

```bash
git clone --depth 1 https://github.com/juhouh/SDAC.git ~/sdac
~/sdac/install/install.sh --list                    # 查看角色与对应指令
~/sdac/install/install.sh --role teacher            # 安装智能助教
~/sdac/install/install.sh --role student            # 安装智能学伴
~/sdac/install/install.sh --role teacher --dry-run  # 只预演，不写入
~/sdac/install/install.sh --role teacher --zip      # 额外产出 zip，供 GUI 导入
```

脚本执行顺序：环境检查 → 重复安装检测 → 备份 → 按角色安装共享 Skill 子集 → 安装专家包 → 更新注册表 → 打印下一步。
退出码 `0` 成功或已安装、`1` 安装失败、`2` 用法错误；失败时会给出备份路径与回滚方式。

### 方式三 · 发布包安装（走 zip，适合离线分发）

把发布包（`SDAC-<版本>-<时间戳>.zip`）发给用户，对方解压后**一条命令即可**——包内自带安装器：

```bash
cd SDAC-<版本>-<时间戳>     # 解压后的目录
./install/install.sh --list            # 查看角色
./install/install.sh --role teacher    # 安装教师端（含 cc-design）
./install/install.sh --role student    # 安装学生端（不含 cc-design）
```

安装器会自动识别自己是「仓库」还是「发布包」，并按角色解压对应 zip、复制共享 Skill、写入注册表。
**Windows**：用 Git Bash 执行同样命令。

> 若用户完全不用命令行，见下方「方式四 · 纯手动」。

### 方式四 · 纯手动（GUI 导入）

#### 前置：装共享 Skill（所有人必做，只做一次）

共享内核不是专家包，**不能随专家包自动安装**，必须先放入用户级技能目录：

```bash
# 教师端（三个）
cp -R shared-skills/teaching-core shared-skills/learning-activities shared-skills/cc-design ~/.workbuddy/skills/
# 学生端（两个，不装 cc-design）
cp -R shared-skills/teaching-core shared-skills/learning-activities ~/.workbuddy/skills/
```

> 缺 `teaching-core` / `learning-activities`：专家激活直接失败。
> `cc-design` 仅教师端需要（备课期生成学习内容载体）。

### 教师端

1. 完成前置；
2. WorkBuddy →「专家中心 → 我的专家 → 导入」→ 选择 `teaching-assistant-*.zip`；
3. 新开会话 → 出现「**MTT智能助教**」（数智化课程建设与备课专家）。

### 学生端

1. 完成前置；
2. 同上导入 `learning-buddy-*.zip`；
3. 新开会话 → 出现「**MTT智能学伴**」（个性化学习引导专家）。

同机两者共存时，内核**只装一次**；两端版本号相互独立（教师端 `1.5.x`、学生端 `1.5.x` 各自升级，不要求同号）。

## 四、版本与发布

- 版本唯一来源 = `plugins/<包>/.codebuddy-plugin/plugin.json` 的 `version`；
- 发版流程：改版本 → `deploy.sh --release` → `package.sh` → 打 tag（`v<教师端>+v<学生端>`）→ Release 挂三件套 zip 与 `SHA256SUMS.txt`；
- 变更说明单一事实源 = `tools/dist-template/changelog.md`，会同时注入发布包的 `BUILD-INFO.txt` 与独立分发包 `README.md`。

## 五、许可

| 范围 | 许可 | 文件 |
|---|---|---|
| `tools/**`、`plugins/**` 的配置与模板、根目录构建文件 | **MIT** | [`LICENSE`](LICENSE) |
| 教学法与条文文本 `shared-skills/teaching-core/**`（含默认随附的 `learning-activities`、`cc-design`） | **CC BY-NC-SA 4.0** | [`shared-skills/teaching-core/LICENSE`](shared-skills/teaching-core/LICENSE) |

- CC BY-NC-SA 4.0 = 署名 + **非商业性使用** + 相同方式共享；教学与学术研究不受限，商业用途需另行授权。
- 学术引用建议：`双端教学智能体（SDAC：Specification-Driven Dual-Agent Course），Dr.H，陕西师范大学，2026。许可：CC BY-NC-SA 4.0。`
