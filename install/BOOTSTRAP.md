# 自举安装入口（给智能体执行）

> 本文件是**可机械执行**的安装入口。当用户给出 SDAC 仓库地址并说
> 「安装智能助教」或「安装智能学伴」时，按本文件顺序执行，不要自行发挥。

## 0. 前置判定（逐条，任一不满足即停止并说明原因）

| 检查 | 命令 | 不满足时的回答 |
|---|---|---|
| 有终端权限 | — | 「我无法在本会话执行命令，请改用命令行方式：见仓库 `install/install.sh`」 |
| 有 git | `command -v git` | 「未安装 git，请先安装（macOS: `xcode-select --install`）」 |
| WorkBuddy 已装 | `[ -d ~/.workbuddy ]` | 「请先安装并启动一次 WorkBuddy」 |
| 系统为 macOS/Linux | `uname -s` | Windows：转「1W. Windows 分支」 |

## 1. 解析用户意图

从用户消息中取出两样东西：

1. **仓库地址**：消息里第一个 `http(s)://` 开头的地址（GitHub 仓库根）。
   **默认地址**：`https://github.com/juhouh/SDAC` —— 用户只说「安装智能助教」而未给地址时用它；
   若该地址已失效（仓库迁移/更名），**不要猜**，请用户提供新地址。
   若用户只给了 `owner/repo` 形式，补全为 `https://github.com/<owner>/<repo>`。
2. **角色**（严格按词匹配，不得互换）：

| 用户指令含 | 角色 | 说明 |
|---|---|---|
| `安装智能助教` / `安装 MTT智能助教` / `安装教师端` | `teacher` | 教师端（智慧教学助手 → MTT智能助教） |
| `安装智能学伴` / `安装 MTT智能学伴` / `安装学生端` | `student` | 学生端（智能学伴 → MTT智能学伴） |

- 两者都没提到 → **只问一句**「要装教师端（安装智能助教）还是学生端（安装智能学伴）？」，不要猜。
- 两个都要 → 依次执行 teacher、student，反馈分成两段。
- 同时说了「卸载/删除」→ 转 `install/SKILL.md` 的卸载步骤，不执行安装。

## 2. 取得仓库（不要用 `curl | bash`，必须落地后执行，便于审计）

```bash
DEST="$HOME/sdac"
if [ -d "$DEST/.git" ]; then
  git -C "$DEST" pull --ff-only --depth 1 || true      # 已有仓库：先更新
else
  git clone --depth 1 <仓库地址> "$DEST"
fi
[ -f "$DEST/install/roles.json" ] || {
  echo "❌ 仓库不完整：缺少 install/roles.json（可能是分支不对或 clone 中断）"
  exit 1
}
```

> 若 `$HOME/sdac` 已存在但**不是** SDAC 仓库（无 `install/roles.json`），换目录 `~/sdac-$(date +%s)`，不要覆盖用户已有目录。

## 3. 执行安装

```bash
"$DEST/install/install.sh" --role <teacher|student>
```

- 先看退出码：`0` 成功或已安装、`1` 失败、`2` 用法错误。
- 想先让用户确认动作，可先跑 `--dry-run` 并把输出贴给用户。

## 4. 按结果反馈（三种，不得混用）

| 退出码与输出特征 | 反馈要点 |
|---|---|
| `0` 且含「无需重复安装」 | 说明**已装且内容一致**，列出共享 Skill 自检结果；给出 `--force`（覆盖）与「先 `git pull` 再装」（升级）两条出口 |
| `0` 且含「安装成功」 | 说明装了**哪个专家包 + 哪几个共享 Skill**（教师端 3 个含 `cc-design`；学生端 2 个不含）；给出备份路径；**必须强调「新开会话才生效」** |
| `1` | 按 stderr 关键词给处置：`未找到 WorkBuddy 配置目录` / `仓库内容不完整` / `无法创建目录` / `未找到注册表` / `注册表写入失败`；同时给出备份路径与回滚方式 |
| `2` | 角色参数错误：提示可用 `--list` 查看，并重复两条正确指令 |

反馈时**不要**只说「装好了」——必须包含：装了什么、装在哪、下一步、如何验证。

## 5. 安装后的固定收尾话术

> 请**新开一个会话**，在「专家中心 → 我的专家」确认出现「MTT智能助教」/「MTT智能学伴」。
> 旧会话不会热加载新配置。

## 1W. Windows 分支

`install.sh` 是 bash 脚本。Windows 用户二选一：

- 用 **Git Bash** 或 **WSL** 执行第 2、3 步（命令相同）；
- 或走图形方式：`install.sh --role <角色> --zip` 产出 zip（需 bash），再在「专家中心 → 我的专家 → 导入」选择该 zip，
  并**先手动把 `shared-skills` 下该角色所需目录拷到 `%USERPROFILE%\.workbuddy\skills\`**
  （教师端：`teaching-core`、`learning-activities`、`cc-design`；学生端：前两个）。

## 6. 禁止事项

- ❌ 不要 `curl <脚本> | bash`（未审计执行）。
- ❌ 不要手工拷贝文件或直接改 `installed_plugins.json` 来代替 `install.sh`。
- ❌ 不要把「安装智能助教」装成 `learning-buddy`，或反之。
- ❌ 不要只装专家包、不装共享 Skill（激活会直接失败）。
- ❌ 不要给教师端漏装 `cc-design`（备课期生成学习内容载体时会失败）。
