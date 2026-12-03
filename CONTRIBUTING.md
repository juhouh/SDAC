# 贡献与维护须知

> 本仓库是 SDAC 的**唯一源码目录**。任何修改只在 `~/sdac`（或你的 clone）里做，
> 通过 `tools/deploy.sh` 生效。**不要**直接改 `~/.workbuddy/**`——那是部署产物。

## 一、改什么、必须同时改哪里

系统的名字与身份分散在多个落点，**只改一处即为半修**（历史上已踩过四次）。按下表成对修改：

### 1. 专家显示名 / 职业 / 专长（`plugin.json`）

| 字段 | 位置一 | 位置二（必须同值） |
|---|---|---|
| `displayName.zh` | `plugins/<包>/.codebuddy-plugin/plugin.json` | `plugins/<包>/agents/<包>.md` 的 frontmatter `displayName.zh` |
| `profession.zh` | 同上 | 同上（frontmatter `profession.zh`） |
| `tags`（专长） | 仅 `plugin.json` | frontmatter **无**此字段，无需改 |

> ⚠️ 只改 `plugin.json` 会导致「专家卡显示 A、会话内身份显示 B」。

### 2. 角色名（如「MTT智能助教」/「MTT智能学伴」）

改了角色名，以下**全部**要同步，否则发布物/页面会残留旧名：

| 落点 | 说明 |
|---|---|
| 两个专家包内 `README.md`、`skills/*/SKILL.md`、`skills/course-init/templates/ROLE.md` | 角色指代 |
| `shared-skills/teaching-core/SKILL.md`、`references/role-access.md` | 内核的双角色矩阵与绑定清单 |
| `plugins/learning-buddy/skills/learning-platform/templates/*.html`（3 个） | 学生工作台**页脚**印的是教师端/学生端角色名 |
| `tools/dist-template/README.md.tmpl`、两份 `安装说明.md.tmpl` | 发布文案（**最容易漏**） |
| `tools/dist-template/` 的子目录名、`package.sh` 里的目录常量 | 二者必须一致，否则打包报 `FileNotFoundError` |
| `docs/` 下的手册与说明（教师端/学生端用户手册、操作手册、安装说明） | 对外文档 |
| `docs/SDAC-命名规范.md` | 命名单一事实源，须补变更记录 |

**不要改**：`profile.md` 的交流风格枚举（`socratic` 等）——那是功能字段，不是角色名。

### 3. 系统全称 / 副标 / 字母释义

唯一事实源 = `docs/SDAC-命名规范.md`。改全称时连带：字母表、三步逻辑链、首现句式（中英）、易错提醒、变更记录。
**缩写 SDAC 不变**；复合定语（如 `Driven`）不参与缩略，须在规范里显式写明。

### 4. 发布包命名前缀

`tools/package.sh` 中有 6 处（输出目录、汇总 zip、BUILD-INFO 标题、INSTALL 模板行、两条末尾提示），
另加 `tools/dist-template/README.md.tmpl`、`docs/INSTALL.md`、命名规范。改完必须 `bash -n` + 跑一次打包。

## 二、修改后的验证（三步，缺一不可）

```bash
./tools/deploy.sh        # 部署（含自检）
./tools/verify.py        # 12 项一致性
# 新开会话，确认行为/显示符合预期（旧会话持有旧配置，不会热加载）
```

涉及回归基线时，另在工作区跑 `./tools/run-system-test.sh L1`（该脚本仍在课程工作区，未迁入本仓库）。

## 三、版本纪律

- `version` 唯一来源 = `plugin.json`；
- **自用迭代**：`deploy.sh`（同版本覆盖当前 cache，热更新）；
- **对外发布**：先递增版本，再 `deploy.sh --release`（目标版本目录已存在则拒绝）；
- 两端版本**解耦**，不要求同号；tag 用 `v<教师端>+v<学生端>`；
- 发生内容变更却不升版 = 同一版本号下出现两套内容，禁止。

## 四、提交纪律

- 仓库只放**引擎**：`plugins/`、`shared-skills/`、`tools/`、`docs/`、根配置；
- **禁止入库**：`course/`（课程与学生数据）、`share/`、`releases/`、`*.zip`、`__pycache__`、
  `.DS_Store`、`.orphaned_at`、任何凭据；
- `.gitignore` 已拦，`tools/pre-commit.sh` 二次拦截（拦学生数据 / 二进制 / 凭据）。
  **首次 clone 后安装一次**（`.git/hooks` 不入库，需各自装）：

  ```bash
  cp tools/pre-commit.sh .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
  ```

## 五、脚本硬约束（改 `tools/*.sh` 时）

| 约束 | 原因 |
|---|---|
| 变量后紧跟中文必须写 `${VAR}` | `$VAR（` 会把多字节首字节并入变量名 → `unbound variable` |
| 空数组用 `${ARR[@]+"${ARR[@]}"}` | macOS 自带 bash 3.2 + `set -u` 下 `"${ARR[@]}"` 报 unbound |
| `diff` 放进管道要 `{ diff … \|\| true; }` | `set -o pipefail` 会把 diff 的退出码 1 传染给整条管道 → `set -e` 静默退出 |
| 判差异不要用 `rsync -q -i \| wc -l` | macOS rsync 2.6.9 的 `-q` 会连 itemize 一起抑制，计数恒为 0 |
| 脚本内**不得出现版本号字面量** | 静态断言 `no hardcoded vX.Y.Z` 会扫全文（含注释） |
| 打包必须**从仓库取源** | `package.sh` 先把 `plugins/` 同步到 marketplace 再调打包器（后者要求源在 marketplace 内）；不得直接从 `~/.workbuddy` 取源，否则会把旧码打进包 |
| `install/` 是**双来源**安装器 | 仓库模式读 `plugins/` + `shared-skills/`；发布包模式解压 `<pkg>-*.zip` + `shared-skills-*.zip`。改它时两种模式都要测 |

## 六、新增技能 / 新专家包

1. 放进 `plugins/<新包>/`，含 `.codebuddy-plugin/plugin.json`；
2. `deploy.sh` 会自动发现并部署（遍历 `plugins/*/`）；
3. `verify.py` 会自动纳入一致性检查；
4. 若依赖新的用户级技能，需同时在 `shared-skills/` 下提供，并在 README 安装步骤中说明。
