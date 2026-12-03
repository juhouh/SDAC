# 发版流程 · SDAC

> 版本唯一来源 = `plugins/<包>/.codebuddy-plugin/plugin.json` 的 `version`。
> 两端**独立**升级：只改学生端就只递增学生的版本，教师端保持不变。

## 一、一页流程

```bash
cd ~/sdac

# 1. 改版本（只改有变化的包）
#    plugins/teaching-assistant/.codebuddy-plugin/plugin.json  → "version": "1.5.80"
#    plugins/learning-buddy/.codebuddy-plugin/plugin.json      → "version": "1.5.55"

# 2. 更新变更说明（发布文案的唯一事实源）
#    tools/dist-template/changelog.md

# 3. 发版（预检 → 部署 → 打包 → 生成 notes → 打 tag；不 push）
./tools/release.sh

# 4. 推送
git push origin main --follow-tags
```

## 二、release.sh 做了什么

| 步 | 动作 | 失败即中止 |
|---|---|---|
| 1 | 预检：git 工作区干净、当前分支 `main`、目标版本目录未被占用 | ✅ 零写入中止 |
| 2 | `deploy.sh --release`：部署源码 + 新版本 cache + 注册表，旧版打 `.orphaned_at` | ✅ |
| 3 | `package.sh releases/`：三件套 + 独立分发包 + `SHA256SUMS.txt` | ✅ 自检不过即止 |
| 4 | 生成 `releases/RELEASE-NOTES-<tag>.md`（取自 `docs/CHANGELOG.md` 最新一节） | — |
| 5 | `git tag -a <tag>`（annotated，含 notes 摘要） | — |
| 6 | `gh release create`（自动上传 5 个附件、正文用 notes） | 失败不阻断：tag 与产物仍有效，降级为手动提示 |

`--dry-run` 只做预检与打印；`--no-tag` 跳过打标签；`--no-release` 只打 tag 不建 Release；
`--release-only` 在**tag 已存在**时仅用最近一批产物补建 Release（用于补发/补救）。

**前置（二选一）**：

| 方式 | 一次性准备 | 说明 |
|---|---|---|
| A · gh CLI | `brew install gh && gh auth login` | 首选，交互式授权 |
| B · API token | 写 token 到 `~/.config/sdac/token`（`chmod 600`；fine-grained，仅该仓库 **Contents: Read and write**） | 无需装 gh；脚本 `tools/create-release.sh` 直接调 API |
| C · 手动 | — | 选 tag → 粘贴 notes → 拖附件 |

脚本按 **gh → token → 手动提示** 的顺序降级；任一环节失败都不会让发版失败（tag 与产物始终有效）。
单独补建：`./tools/release.sh --release-only` 或 `./tools/create-release.sh`。

## 三、tag 与产物命名

| 项 | 规则 | 示例 |
|---|---|---|
| tag | `v<教师端>+v<学生端>` | `v1.5.80+v1.5.55` |
| 汇总包 | `SDAC-<双端版本>-<时间戳>.zip` | `SDAC-v1.5.80+v1.5.55-20261204-0912.zip` |
| 三件套 | `teaching-assistant-v<ver>-<stamp>.zip` 等 | 内层包名不含 SDAC 前缀 |
| 独立分发包 | `独立分发包-<双端版本>.zip` | 固定名，重打会覆盖上一份 |

## 四、GitHub Release 附件清单

上传以下 5 个文件（均在 `releases/` 下）：

```
SDAC-<双端版本>-<时间戳>.zip          汇总包（一次分发）
teaching-assistant-v<ver>-<stamp>.zip
learning-buddy-v<ver>-<stamp>.zip
shared-skills-<双端版本>-<stamp>.zip
SHA256SUMS.txt                        三件套全 64 位摘要
```

Release 正文直接粘贴 `releases/RELEASE-NOTES-<tag>.md` 的内容。

> **发布包自带安装器**：`SDAC-*.zip` 内已含 `install/`（install.sh + roles.json + BOOTSTRAP.md + SKILL.md），
> 接收方解压后 `cd SDAC-* && ./install/install.sh --role teacher|student` 即可，无需命令行知识之外的前置步骤。
> 打包自检会校验这四个文件在位（缺失即 `❌ 产物自检失败`）。

## 五、发布后必查（3 项）

```bash
# 1 摘要自校验
cd releases/SDAC-<双端版本>-<时间戳> && shasum -a 256 -c SHA256SUMS.txt

# 2 安装一致性
~/sdac/tools/verify.py

# 3 客户端可加载：新开一个会话，确认专家显示名与专案（专长/职业）为预期值
#    教师端：MTT智能助教 ｜ 学生端：MTT智能学伴
```

## 六、常见误操作

| 误操作 | 后果 | 正确做法 |
|---|---|---|
| 只改 `plugin.json` 不改 `agents/*.md` frontmatter | 专家卡与 agent 身份不一致 | 两处同值（见 `CONTRIBUTING.md`） |
| 版本没递增就 `deploy --release` | 拒绝并零写入 | 先递增版本 |
| 只改 `tools/dist-template/` 不重打包 | 发布物仍是旧文案 | 改完必须 `package.sh` |
| 用客户端「市场更新」覆盖本地包 | 与仓库分叉 | 只用 `deploy.sh` |
| 在 `~/.workbuddy/**` 直接改 | 部署产物被改，`verify.py` 报错 | 改仓库后部署 |

## 七、升级指引

在 **Release 正文**给出升级指引（`tools/release.sh` 生成的 `RELEASE-NOTES-<tag>.md` 已含这一段）：

> 已装过旧版？`cd ~/sdac && git pull && ./tools/deploy.sh`；升级后必须新开会话。

如某批存在破坏性变更（如需手动迁移数据，或专家包版本号跳变），在该节**追加一行**，注明迁移动作与回退方式。

> 注：README 顶部已不再维护升级横幅（正文只讲“是什么 / 怎么装”），升级口径统一以 Release 正文为准。
