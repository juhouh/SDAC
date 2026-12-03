#!/bin/bash
# ============================================================
# 教学智能体系统 · 三件套打包脚本
# 打包内容：MTT智能助教专家包 + MTT智能学伴专家包 + 共享 Skill
# 用途：将系统分享给其他教师/学生使用
# 用法：./tools/package-teaching-system.sh [输出目录(默认 share/)]
# ============================================================
set -euo pipefail

# skill-expert-manager 版本**动态定位**（勿硬编码版本号：内置 Skill 升级后旧路径会失效 —— 2026-09-26 实测 0.1.0 已不存在、实际为 5.6.2-wb.*）
EXPERT_MANAGER="$(ls -d "$HOME"/.workbuddy/plugins/cache/workbuddy-builtin/skill-expert-manager/*/ 2>/dev/null | sort -V | tail -1)"
EXPERT_MANAGER="${EXPERT_MANAGER%/}"
[ -n "$EXPERT_MANAGER" ] || { echo "❌ 未找到 skill-expert-manager（内置 Skill 缓存缺失）"; exit 1; }
BASE="$(cd "$(dirname "$0")/.." && pwd)"
# 唯一源 = 仓库；但内置打包器（package_expert.py）要求源必须位于本机 marketplace 目录内，
# 故打包前先把仓库同步过去（只动源码目录，不碰 cache 与注册表）。
SRC_PLUGINS="$BASE/plugins"
MKT="$HOME/.workbuddy/plugins/marketplaces/my-experts/plugins"
PLUGINS="$MKT"
SKILLS="$BASE/shared-skills"
OUT_ROOT="${1:-$BASE/share}"
# 时间戳：默认取当前时间；可用环境变量 STAMP=... 覆盖（补发/复现同一批次必须固定，否则产物名漂移、独立分发包与三件套会不同批）
STAMP="${STAMP:-$(date +%Y%m%d-%H%M)}"
CACHE="$HOME/.workbuddy/plugins/cache/my-experts"

echo "======================================"
echo "教学智能体系统 · 三件套打包"
echo "======================================"

# 0. 前置校验
echo "--- 前置校验 ---"
for d in "$EXPERT_MANAGER/scripts/package_expert.py" "$PLUGINS/teaching-assistant" "$PLUGINS/learning-buddy" "$SKILLS/teaching-core" "$SKILLS/learning-activities" "$SKILLS/cc-design"; do
  if [ ! -e "$d" ]; then echo "❌ 缺失: $d"; exit 1; fi
done
echo "✅ 组件齐全"

# 0.1 仓库 → 专家目录同步（必须先于版本读取）（打包器要求源在 marketplace 内；只动源码，不碰 cache/注册表）
echo "--- 同步仓库 → 专家目录 ---"
for pkg in teaching-assistant learning-buddy; do
  [ -d "$SRC_PLUGINS/$pkg" ] || continue
  if diff -r -x '__pycache__' -x '*.pyc' -x '*.pyc.*' -x '.DS_Store' -x '.orphaned_at' \
        "$SRC_PLUGINS/$pkg" "$MKT/$pkg" >/dev/null 2>&1; then
    echo "✅ $pkg 已同步"
  else
    echo "ℹ️  $pkg 仓库与专家目录不同 → 同步后打包"
    rsync -a --delete --exclude='.DS_Store' --exclude='__pycache__' --exclude='*.pyc' --exclude='.orphaned_at' \
      "$SRC_PLUGINS/$pkg/" "$MKT/$pkg/"
  fi
done

# 0.1 版本从 plugin.json 动态读取（禁止硬编码，防 INSTALL 版本漂移）
ver_of() { python3 -c "import json,sys;print(json.load(open(sys.argv[1],encoding='utf-8'))['version'])" "$1"; }
LB_VER="$(ver_of "$PLUGINS/learning-buddy/.codebuddy-plugin/plugin.json")"
TA_VER="$(ver_of "$PLUGINS/teaching-assistant/.codebuddy-plugin/plugin.json")"
[ -n "$LB_VER" ] && [ -n "$TA_VER" ] || { echo "❌ 无法读取版本号"; exit 1; }
echo "📌 学习端 learning-buddy v$LB_VER ｜ 教师端 teaching-assistant v$TA_VER"

# 0.3 产物文件名统一带**双端版本 + 时间戳**（版本号走变量拼接，禁硬编码字面量）
SYS_TAG="v${TA_VER}+v${LB_VER}"
OUT="$OUT_ROOT/SDAC-$SYS_TAG-$STAMP"
F_TA="teaching-assistant-v$TA_VER-$STAMP.zip"
F_LB="learning-buddy-v$LB_VER-$STAMP.zip"
F_SK="shared-skills-$SYS_TAG-$STAMP.zip"
echo "📦 产物命名：${F_TA} / ${F_LB} / ${F_SK}"

# 1. 打包两个专家包（package_expert.py 按包名产出，此处重命名带版本+时间戳）
mkdir -p "$OUT"
for name in teaching-assistant learning-buddy; do
  echo "--- 打包 $name ---"
  python3 "$EXPERT_MANAGER/scripts/package_expert.py" "$PLUGINS/$name" "$OUT"
done
[ -f "$OUT/teaching-assistant.zip" ] || { echo "❌ teaching-assistant.zip 未产出"; exit 1; }
[ -f "$OUT/learning-buddy.zip" ] || { echo "❌ learning-buddy.zip 未产出"; exit 1; }
mv "$OUT/teaching-assistant.zip" "$OUT/$F_TA"
mv "$OUT/learning-buddy.zip" "$OUT/$F_LB"

# 2. 复制共享 Skill
echo "--- 复制共享 Skill ---"
mkdir -p "$OUT/shared-skills"
cp -R "$SKILLS/teaching-core" "$OUT/shared-skills/"
cp -R "$SKILLS/learning-activities" "$OUT/shared-skills/"
cp -R "$SKILLS/cc-design" "$OUT/shared-skills/"
echo "✅ shared-skills/teaching-core + learning-activities + cc-design"

echo "--- 复制安装器 ---"
if [ -d "$BASE/install" ]; then
  rm -rf "$OUT/install"
  cp -R "$BASE/install" "$OUT/install"
  chmod +x "$OUT/install/install.sh" 2>/dev/null || true
  echo "✅ install/（install.sh + roles.json + BOOTSTRAP.md + SKILL.md）"
else
  echo "⚠️  未找到 $BASE/install —— 发布包将不含一键安装器"
fi

# 2.5 打包共享 Skill 独立 zip（三件套分别打包）
echo "--- 打包 $F_SK ---"
cd "$OUT"
zip -rq "$F_SK" "shared-skills/"
echo "✅ ${F_SK}（teaching-core + learning-activities + cc-design）"

# 3. 生成安装说明
echo "--- 生成 INSTALL.md ---"
cat > "$OUT/INSTALL.md" <<'INSTALL_EOF'
# 教学智能体系统 · 安装说明（三件套）

> 本系统分为 **三个独立分发包**，共享 Skill 是公共依赖，**必须先装**；教师/学生包按角色分发。

## 三个独立分发包

```
__F_TA__   # MTT智能助教（教师壳：建课/备课/发布）→ 发给教师
__F_LB__   # MTT智能学伴（学生壳：导入/学习/报告）→ 发给学生
__F_SK__        # 共享依赖（teaching-core + learning-activities + cc-design）→ 所有人必装
```

**分发建议**：
- 教师使用：__F_SK__ + __F_TA__
- 学生使用：__F_SK__ + __F_LB__
- 汇总包 SDAC-__SYS_TAG__-__BUILD_TIME__.zip 含全部三部分，可一次分发

## 一键安装（推荐，本包自带安装器）

在本包根目录执行（macOS / Linux）：

```bash
./install/install.sh --list            # 查看角色与对应指令
./install/install.sh --role teacher    # 安装教师端：MTT智能助教（含 cc-design）
./install/install.sh --role student    # 安装学生端：MTT智能学伴（不含 cc-design）
```

脚本依次：环境检查 → 重复安装检测 → 备份 → 按角色复制共享 Skill → 安装专家包 → 更新注册表 → 提示下一步。
退出码：`0` 成功或已安装 ｜ `1` 安装失败 ｜ `2` 用法错误。失败时会给出备份路径与回滚方式。

> **Windows**：用 Git Bash 执行同样命令；或走下方「手动安装」+ GUI 导入。
> **想在对话框里装**：把仓库地址发给智能体并说「安装智能助教」，或让它按 `install/BOOTSTRAP.md` 执行。

## 手动安装（GUI 导入）

### 第 1 步 · 安装共享 Skill（必须先做，所有人）

```bash
# 解压共享依赖包后，将三个目录复制到用户级 skills 目录
unzip __F_SK__
cp -R shared-skills/teaching-core ~/.workbuddy/skills/
cp -R shared-skills/learning-activities ~/.workbuddy/skills/
cp -R shared-skills/cc-design ~/.workbuddy/skills/
# 验证
ls ~/.workbuddy/skills/teaching-core ~/.workbuddy/skills/learning-activities ~/.workbuddy/skills/cc-design
```

> ⚠️ **不装共享 Skill 会导致专家加载失败**（找不到 teaching-core/learning-activities）；**不装 cc-design 会导致讲解动画 HTML 页面生成失败**（载体生成链的动画引擎缺失——学习内容载体现由**教师端备课期**生成；备课模块已由 8 个并为 7 个，「交互式动画生成规范」并入「内容生成规范」，成为其下的**表项 ⑤（当前为必选）**，不再是可选的子节）。

### 第 2 步 · 导入专家包

在 WorkBuddy 中：**【专家中心 → 我的专家 → 导入】**，选择 `__F_TA__` 和 `__F_LB__` 分别导入。

### 第 3 步 · 验证

1. 专家中心应出现「MTT智能助教」（紫色教师头像）与「MTT智能学伴」（蓝色学生头像）
2. 开新会话激活任一专家，应正常加载内核（不报"找不到 teaching-core"）
3. 打开发布后的**工作台共享链接**，页面底部应显示「数据源 LIVE ｜ SDK 已注入」；若显示 `OFFLINE`，说明你打开的是**资料库里的原始文件**而非发布链接——此时数据不会入库，请改用共享链接

## 使用流程速览

### 教师（MTT智能助教）

1. `创建课程《XX》` → 按引导完成课程概述 / 知识库 / 教学逻辑 / 学习日历
   - 建知识库若选**「基于教学内容材料创建」**，Agent 会**先请你给出材料目录或文件**（不会自行去别处找材料）
2. 系统**自动创建该课教学工作台并发布**（资料库中新建一个以课程名命名的目录，同名课程自动加 `-2`、`-3` 区分），随后你会拿到两样东西：
   - **学生入口链接** → 发给学生（他们在这里注册，你审核后放行）
   - **教师账号** → 用户名 `admin` ／ 初始密码 `Admin@2026`（**首次登录会强制修改密码**）
3. `备课，针对XX` → 按 **7 模块**定义备课规范 → **生成讲解正文（需你确认）** → **生成 HTML 学习内容** → **HTML 学习内容机械校验 + 你本人审阅**
4. `发布备课包` → 链接与版本**自动写入工作台**

> ⚠️ **备课不是「定义完 7 模块就算完成」**：必须先走完**载体生成与校验**并确认无问题，备课包才可发布。未走完时系统会明确提示「尚未完成 / 不可发布」，**不会静默标记完成**。

### 学生（MTT智能学伴）

1. 打开教师发的**课程工作台** → 点「复制」得标准指令 → 粘给学伴（**A 段：课程包，每门课一次**）
2. 教师发布备课包后 → 同样从工作台复制**备课包指令**粘贴导入（**B 段：每个学习单元一次**）
3. 说 **`开始学习`** → 学伴先呈现本单元的**学习内容**（讲解与演示 HTML，可在成果区「在本页打开」）→ **先读完**
4. 读完说 **`开始学习任务`** → 启动本单元任务链（阶段 1 讲解 + 目标达成测评 → 阶段 2 费曼 / 讨论 / 测验）
5. `上传学习报告` → 报告发到自己的资料库并设为「链接可读」→ 把链接给教师

> **两个口令不是同义**：`开始学习` = 进入本单元、**先看学习内容**；`开始学习任务` = **读完内容后**启动任务链。只导入课程包（A 段）时还没有备课包，此时「开始学习」无内容可看——需等教师发布该单元备课包并导入。

## 版本说明

- 系统版本：学习端 learning-buddy **v__LB_VER__** ｜ 教师端 teaching-assistant **v__TA_VER__**
- 打包时间：__BUILD_TIME__（构建信息见 `BUILD-INFO.txt`）
- 共享内核（teaching-core / learning-activities / cc-design）随本包同步；其中 **cc-design 为 2.0.4**（版本记录见其 `_meta.json`），另两个不带独立版本号
- 共享内核单实例：修改 shared-skills 后重新打包，两端同时生效
- 三个分发包相互独立：__F_SK__ 必须最先安装，教师/学生包按角色分发
- 安装后如需校验：`validate_expert.py <专家目录>` 或重新导入
INSTALL_EOF

# 3.5 注入版本号 + 产物文件名 + 生成构建信息
CHANGELOG_MD="$BASE/tools/dist-template/changelog.md"
python3 - "$OUT/INSTALL.md" "$LB_VER" "$TA_VER" "$STAMP" "$SYS_TAG" "$F_TA" "$F_LB" "$F_SK" "$CHANGELOG_MD" <<'PY'
import sys, os, hashlib
inst, lb, ta, stamp, sys_tag, f_ta, f_lb, f_sk, changelog_md = sys.argv[1:10]
p = inst
txt = open(p, encoding="utf-8").read()
for k, v in [("__LB_VER__", lb), ("__TA_VER__", ta), ("__BUILD_TIME__", stamp),
             ("__SYS_TAG__", sys_tag), ("__F_TA__", f_ta), ("__F_LB__", f_lb), ("__F_SK__", f_sk)]:
    txt = txt.replace(k, v)
assert "__" not in txt.replace("__pycache__", ""), "INSTALL.md 仍有未注入占位符"
open(p, "w", encoding="utf-8").write(txt)
out = os.path.dirname(p)

def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]

lines = [
    "# 构建信息 · SDAC",
    "",
    f"- 构建时间戳：{stamp}",
    f"- 系统版本标记：{sys_tag}（教师端 v{ta} ｜ 学生端 v{lb}）",
    f"- 学习端 learning-buddy：v{lb}",
    f"- 教师端 teaching-assistant：v{ta}",
    "- 共享内核：teaching-core / learning-activities / cc-design（cc-design 当前版本 2.0.4；其余随包同步）",
    "",
    "## 产物摘要（sha256 前 16 位）",
    "",
]
for f in [f_ta, f_lb, f_sk]:
    fp = os.path.join(out, f)
    if os.path.exists(fp):
        lines.append(f"- {f}  {sha(fp)}  {os.path.getsize(fp)} bytes")
# 本批实质变更：单一事实源 = dist-template/changelog.md（与独立分发包 README 第六节同源，禁两处各写一份）
lines += ["", "## 本批实质变更", ""]
if os.path.isfile(changelog_md):
    lines.append(open(changelog_md, encoding="utf-8").read().strip())
else:
    lines.append(f"（未提供 {changelog_md}）")
lines += ["", "## 自检口径补充", "", "```bash",
          "shasum -a 256 -c SHA256SUMS.txt                  # 三件套全 64 位摘要自校验",
          f"unzip -t {f_lb} | tail -1   # CRC 校验（其余两个包同理）", "```"]
open(os.path.join(out, "BUILD-INFO.txt"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("✅ INSTALL.md 版本已注入 v%s / v%s；BUILD-INFO.txt 已生成（含变更说明）" % (lb, ta))
PY
echo "✅ INSTALL.md / BUILD-INFO.txt 就绪"

# 3.6 三件套全 64 位摘要（BUILD-INFO 内嵌的是前 16 位；此文件供接收方 shasum -c）
python3 - "$OUT" "$F_TA" "$F_LB" "$F_SK" <<'PY'
import sys, os, hashlib
out, a, b, c = sys.argv[1:5]
lines = []
for f in (a, b, c):
    h = hashlib.sha256(open(os.path.join(out, f), "rb").read()).hexdigest()
    lines.append(f"{h}  {f}")
open(os.path.join(out, "SHA256SUMS.txt"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("✅ SHA256SUMS.txt 已生成（三件套全 64 位摘要）")
PY

# 4. 汇总 zip（文件名含双端版本 + 时间戳）
echo "--- 汇总打包 ---"
cd "$OUT_ROOT"
rm -rf "/tmp/pkg-test" 2>/dev/null || true
zip -rq "SDAC-$SYS_TAG-$STAMP.zip" "$(basename "$OUT")"

# 5. 产物自检（包内 plugin.json 版本 = 源；关键条文与共享 Skill 已入包）
echo "--- 产物自检 ---"
python3 - "$OUT" "$PLUGINS" "$LB_VER" "$TA_VER" "$F_TA" "$F_LB" "$F_SK" <<'PY'
import sys, os, json, zipfile
out, plugins, lb, ta, F_TA, F_LB, F_SK = sys.argv[1:8]
PKG_ZIP = {"learning-buddy": F_LB, "teaching-assistant": F_TA}
bad = []
for pkg, want in [("learning-buddy", lb), ("teaching-assistant", ta)]:
    zp = os.path.join(out, PKG_ZIP[pkg])
    if not os.path.exists(zp):
        bad.append(f"{PKG_ZIP[pkg]} 缺失"); continue
    with zipfile.ZipFile(zp) as z:
        names = z.namelist()
        pj = next((n for n in names if n.endswith(".codebuddy-plugin/plugin.json")), None)
        if not pj:
            bad.append(f"{PKG_ZIP[pkg]} 无 plugin.json"); continue
        got = json.loads(z.read(pj).decode("utf-8"))["version"]
        if got != want:
            bad.append(f"{PKG_ZIP[pkg]} 内版本 {got} ≠ 源 {want}")
        else:
            print(f"  ✅ {PKG_ZIP[pkg]} 版本 {got} 与源一致（{len(names)} 个条目）")
    src = f"{plugins}/{pkg}"
    # 可忽略文件：打包器按约定排除的字节码缓存与系统文件，不参与比对
    def ignorable(rel):
        base = os.path.basename(rel)
        return ("__pycache__" in rel.split(os.sep) or rel.endswith((".pyc", ".pyo"))
                or base in (".DS_Store", ".orphaned_at", "Thumbs.db"))
    with zipfile.ZipFile(zp) as z:
        inn = set(z.namelist())
        src_files = [os.path.relpath(os.path.join(r, f), src)
                     for r, _, fs in os.walk(src) for f in fs if not ignorable(os.path.join(r, f))]
        miss = [rel for rel in src_files if f"{pkg}/" + rel not in inn]
        skipped = [f for r, _, fs in os.walk(src) for f in fs if ignorable(os.path.join(r, f))]
    if skipped:
        print(f"  ℹ️  {pkg} 源目录含 {len(skipped)} 个可忽略文件（__pycache__ 等），已排除比对")
    if miss:
        bad.append(f"{PKG_ZIP[pkg]} 缺 {len(miss)} 个文件，如 {miss[:2]}")
    else:
        print(f"  ✅ {PKG_ZIP[pkg]} 覆盖源目录全部源文件（{len(src_files)} 个，无缺漏）")
    # 反向：包内是否混入源目录不存在的文件（陈旧/多余文件，或误入的字节码缓存）
    with zipfile.ZipFile(zp) as z:
        payload = {n[len(pkg) + 1:] for n in z.namelist()
                   if not n.endswith("/") and n.startswith(f"{pkg}/")}
    src_all = {os.path.relpath(os.path.join(r, f), src) for r, _, fs in os.walk(src) for f in fs}
    extra = sorted(payload - src_all)
    junk = sorted(p for p in payload if p in src_all and ignorable(p))
    if extra:
        bad.append(f"{PKG_ZIP[pkg]} 含源目录不存在的文件 {len(extra)} 个，如 {extra[:2]}")
    else:
        print(f"  ✅ {PKG_ZIP[pkg]} 无多余文件（包内 {len(payload)} 个文件均可在源目录找到）")
    if junk:
        print(f"  ⚠️  {PKG_ZIP[pkg]} 含 {len(junk)} 个可忽略文件（字节码缓存等），建议清理后重打包：{junk[:2]}")

# 反向探针：已退役技能不得进分发包——防「技能复活」静默入包
_RETIRED = ("skills/feedback/", "skills/course-console/")
for pkg in ("learning-buddy", "teaching-assistant"):
    with zipfile.ZipFile(os.path.join(out, PKG_ZIP[pkg])) as z:
        hit = [n for n in z.namelist() if any(s in n for s in _RETIRED)]
    if hit:
        bad.append(f"{PKG_ZIP[pkg]} 混入已退役技能 {len(hit)} 个条目，如 {hit[:2]}")
    else:
        print(f"  ✅ {PKG_ZIP[pkg]} 不含已退役技能（feedback / course-console）")

# 关键条文抽查：本次发版的核心内容必须在包内
# ★ 本轮更新（口径变更）：原探针含「学生指定驱动」——该口径已**废止**（载体离线化：
#   学生端零生成），探针未同步会让「L1 绿而打包红」（上轮出包记过的坑：探针落后于条文）。
#   探针必须与**现行条文**同口径，一律跟着条文改。
#   注：本文件禁用版本字面量（防 INSTALL 版本漂移），故此处不写版本号。
probe = [(F_LB, "agents/learning-buddy.md", ["文件名安全化", "任务名兜底归属", "开始学习任务", "学生端零生成", "carrier_ok", "carrier-manifest"]),
         (F_LB, "skills/learning-platform/scripts/generate_workspace.py", ["safe_name", "effective_kps", "warn_misplaced_html", "carrier_present"]),
         # 条文侧判据（2026-10-08 补盲区）：该 SKILL.md 此前**完全不在探针内**，且其判据条文曾落后实现；
         #   探针锚在「读安装清单」而非函数名，防条文回退为「扫文件名」而出包仍绿。
         (F_LB, "skills/learning-platform/SKILL.md",
          ["read_carrier_manifest", "不参与 `carrier_ok` 判定"]),
         (F_LB, "skills/course-import/SKILL.md", ["载体安装", "学生端零生成", "写安装清单", "install-carriers"]),
         # 载体判据修复链（安装清单为权威判据 · 消解端到端测验登记的 D1/D2）
         # ★ 注释里**禁写版本号字面量**——L1 的「打包脚本无硬编码版本号」会把注释一并扫入
         #   （实测踩过：注释含版本串 → 该断言翻红，而脚本逻辑其实无碍）
         # ★ 必须交叉守护：漏包 / 漏写清单 → carrier_ok 恒 false「装了却学不了」，且不报错
         (F_LB, "skills/course-import/scripts/install-carriers.py",
          ["carrier-manifest", "carrier-index", "installed_at"]),
         (F_LB, "skills/learning-platform/templates/task-detail.html",
          ["非本单元教师发布", "carrier_ok"]),
         # 教师端载体链（本轮新增核心交付链：生成 → 校验 → 分发）
         (F_TA, "skills/content-carrier/SKILL.md", ["lessons/", "carrier-index", "kb-fingerprint", "carrier-lint"]),
         (F_TA, "skills/content-build/SKILL.md", ["Step 8", "Step 9", "carrier-lint.py"]),
         (F_TA, "skills/prepare/scripts/carrier-lint.py", ["PASS", "REPORT", "BLOCK", "carrier-index", "kb-fingerprint"]),
         (F_TA, "skills/prepare/SKILL.md", ["Step 8", "Step 9", "第 6 组"]),
         (F_TA, "skills/publish/SKILL.md", ["lessons/{topic}", "carrier-lint.py"]),
         # 教学工作台四件套（母版 / 表结构 / 生成脚本 / 发布同步脚本）——本轮纳入产物自检
         # 用中文文件名 endswith 匹配，兼作「文件名未被破坏」的断言（Step 8 按该名找母版）
         (F_TA, "skills/course-init/templates/课程教学管理工作台.html",
          ["{{COURSE_NAME}}", "{{TABLE_COURSE}}", "{{WORKBENCH_VERSION}}", "function copyPkg", "function showUseDialog"]),
         (F_TA, "skills/course-init/templates/workbench-tables.json",
          ["{{COURSE_NAME}}", "template_version"]),
         (F_TA, "skills/course-init/scripts/build_workbench.py",
          ["{{COURSE_NAME}}", "def cmd_schemas", "def cmd_build", "def cmd_config"]),
         (F_TA, "skills/publish/scripts/sync_console.py",
          ["norm_name", "pick_record", "def main"]),
         (F_TA, "skills/course-init/SKILL.md",
          ["### Step 8 · 创建并发布本课教学工作台", "重跑 = 覆盖同一页面", "失败不阻断"]),
         # 探针须与 L1 守护的条文同口径（出包轮修正：原探针措辞落后于已升级的条文 → 误报失败）
         (F_TA, "skills/publish/SKILL.md",
          ["### Step 3.6 · 同步课程教学管理工作台", "只认课程级", "不得改读其他课程的配置"])]
for zp_name, rel, kws in probe:
    with zipfile.ZipFile(os.path.join(out, zp_name)) as z:
        inner = next((n for n in z.namelist() if n.endswith(rel)), None)
        if not inner:
            bad.append(f"{zp_name} 缺 {rel}"); continue
        txt = z.read(inner).decode("utf-8")
        lack = [k for k in kws if k not in txt]
        if lack:
            bad.append(f"{zp_name}:{rel} 缺关键内容 {lack}")
        else:
            print(f"  ✅ {zp_name} {rel} 关键条文齐备")

# 共享 Skill 入包
with zipfile.ZipFile(os.path.join(out, F_SK)) as z:
    for need in ["shared-skills/teaching-core/SKILL.md"]:
        if need not in z.namelist():
            bad.append(f"{F_SK} 缺 {need}")
    import re
    cs = next((n for n in z.namelist() if n.endswith("teaching-core/references/course-schema.md")), None)
    if cs and "文件命名安全化规则" in z.read(cs).decode("utf-8"):
        print(f"  ✅ {F_SK} 含 teaching-core 且安全化规则在包内")
    else:
        bad.append(f"{F_SK} 的 course-schema.md 缺「文件命名安全化规则」")

# 共享 Skill 双向完整性（源 = 用户级 skills 下三个目录；包内置于 shared-skills/ 下）
sk_root = os.path.expanduser("~/.workbuddy/skills")
with zipfile.ZipFile(os.path.join(out, F_SK)) as z:
    sk_zip = {n for n in z.namelist() if not n.endswith("/")}
for sk_name in ("teaching-core", "learning-activities", "cc-design"):
    src_dir = os.path.join(sk_root, sk_name)
    if not os.path.isdir(src_dir):
        bad.append(f"共享 Skill 源目录缺失：{src_dir}")
        continue
    rels = [os.path.relpath(os.path.join(r, f), src_dir) for r, _, fs in os.walk(src_dir) for f in fs]
    want = {x for x in rels if not ignorable(x)}
    raw = {n[len(f"shared-skills/{sk_name}/"):] for n in sk_zip
           if n.startswith(f"shared-skills/{sk_name}/")}
    got = {x for x in raw if not ignorable(x)}
    miss2, extra2 = sorted(want - got), sorted(got - want)
    if miss2 or extra2:
        bad.append(f"{F_SK}/{sk_name} 不一致：缺 {miss2[:2]} 多 {extra2[:2]}")
    else:
        print(f"  ✅ {F_SK}/{sk_name} 双向完整（{len(want)} 个文件）")
    sk_junk = sorted(x for x in raw if ignorable(x))
    if sk_junk:
        print(f"  ⚠️  {F_SK}/{sk_name} 含 {len(sk_junk)} 个可忽略文件：{sk_junk[:2]}")

# 一键安装器必须在包内（缺失则接收方只能手动装，与 INSTALL 说明不符）
for need in ("install/install.sh", "install/roles.json", "install/BOOTSTRAP.md", "install/SKILL.md"):
    if not os.path.exists(os.path.join(out, need)):
        bad.append(f"发布包缺 {need}（INSTALL.md 已宣称支持一键安装）")

if bad:
    print("❌ 产物自检失败：")
    for b in bad:
        print("   - " + b)
    sys.exit(1)
print("✅ 产物自检通过")
PY

# 5.5 独立分发包（按角色分发：三个子目录各含一个 zip + 专用安装说明）
#   模板单一事实源 = tools/dist-template/（README.md.tmpl / <子目录>/安装说明.md.tmpl / changelog.md）
#   ★ 中文目录名必须用 Python zipfile 写入（自动带 UTF-8 标志 0x0800），macOS zip 会让 Windows 解压乱码
#   ★ 模板与 changelog 只存占位符与文案，**不写版本字面量**——版本一律由 SYS_TAG/TA_VER/LB_VER 注入
echo "--- 生成独立分发包 ---"
DIST_TPL="$BASE/tools/dist-template"
DIST_NAME="独立分发包-$SYS_TAG"
DIST_ZIP="$OUT_ROOT/$DIST_NAME.zip"
if [ ! -d "$DIST_TPL" ]; then
  echo "⚠️  缺少模板目录 $DIST_TPL —— 跳过独立分发包（三件套已正常产出）"
else
python3 - "$OUT" "$DIST_TPL" "$OUT_ROOT" "$DIST_NAME" "$SYS_TAG" "$TA_VER" "$LB_VER" "$STAMP" "$F_TA" "$F_LB" "$F_SK" <<'PY'
import os, sys, shutil, hashlib, zipfile

out, tpl, out_root, dist_name, sys_tag, ta, lb, stamp, f_ta, f_lb, f_sk = sys.argv[1:12]
dist_dir = os.path.join(out_root, dist_name)
dist_zip = dist_dir + ".zip"
SUBS = [("01-教师端-MTT智能助教", f_ta), ("02-学生端-MTT智能学伴", f_lb), ("03-共享依赖-必装", f_sk)]
bad = []

def kb(p):
    return str(round(os.path.getsize(p) / 1024))

changelog = open(os.path.join(tpl, "changelog.md"), encoding="utf-8").read().strip()
if lb not in changelog and ta not in changelog:
    print(f"  ⚠️  changelog.md 未提及本批版本（{ta} / {lb}）——请更新变更说明")

rep = {"{{SYS_TAG}}": sys_tag, "{{TA_VER}}": ta, "{{LB_VER}}": lb, "{{STAMP}}": stamp,
       "{{F_TA}}": f_ta, "{{F_LB}}": f_lb, "{{F_SK}}": f_sk,
       "{{KB_TA}}": kb(os.path.join(out, f_ta)), "{{KB_LB}}": kb(os.path.join(out, f_lb)),
       "{{KB_SK}}": kb(os.path.join(out, f_sk)), "{{CHANGELOG}}": changelog}

def render(txt):
    for k, v in rep.items():
        txt = txt.replace(k, v)
    left = [m for m in ("{{",) if m in txt]
    return txt, left

if os.path.isdir(dist_dir):
    shutil.rmtree(dist_dir)
os.makedirs(dist_dir)
for d, zp in SUBS:
    os.makedirs(os.path.join(dist_dir, d))
    shutil.copy2(os.path.join(out, zp), os.path.join(dist_dir, d, zp))

jobs = [("README.md.tmpl", "README.md")] + [(f"{d}/安装说明.md.tmpl", f"{d}/安装说明.md") for d, _ in SUBS]
for src_rel, dst_rel in jobs:
    txt = open(os.path.join(tpl, src_rel), encoding="utf-8").read()
    txt, left = render(txt)
    if left:
        bad.append(f"{src_rel} 仍有未替换占位符")
    dst = os.path.join(dist_dir, dst_rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    open(dst, "w", encoding="utf-8").write(txt)

lines = []
for d, zp in SUBS:
    h = hashlib.sha256(open(os.path.join(dist_dir, d, zp), "rb").read()).hexdigest()
    lines.append(f"{h}  {d}/{zp}")
open(os.path.join(dist_dir, "SHA256SUMS.txt"), "w", encoding="utf-8").write("\n".join(lines) + "\n")

with zipfile.ZipFile(dist_zip, "w", zipfile.ZIP_DEFLATED) as z:
    z.write(dist_dir, dist_name + "/")
    for d, _ in SUBS:
        z.write(os.path.join(dist_dir, d), f"{dist_name}/{d}/")
    for rel in ["README.md", "SHA256SUMS.txt"] + [f"{d}/{f}" for d, _ in SUBS for f in os.listdir(os.path.join(dist_dir, d))]:
        z.write(os.path.join(dist_dir, rel), f"{dist_name}/{rel}")

# 自检：UTF-8 标志 / 条目与磁盘一致 / 内层 zip 与三件套同源
with zipfile.ZipFile(dist_zip) as z:
    infos = z.infolist()
    for i in infos:
        if not i.flag_bits & 0x800:
            bad.append(f"非 UTF-8 标志条目：{i.filename}")
    want = {dist_name + "/", dist_name + "/README.md", dist_name + "/SHA256SUMS.txt"}
    for d, _ in SUBS:
        want.add(f"{dist_name}/{d}/")
        for f in os.listdir(os.path.join(dist_dir, d)):
            want.add(f"{dist_name}/{d}/{f}")
    got = {i.filename for i in infos}
    if got != want:
        bad.append(f"条目集合不一致：缺 {sorted(want - got)[:2]} 多 {sorted(got - want)[:2]}")
    for i in infos:
        if i.is_dir():
            continue
        rel = i.filename[len(dist_name) + 1:]
        if open(os.path.join(dist_dir, rel), "rb").read() != z.read(i.filename):
            bad.append(f"包内与磁盘内容不一致：{rel}")
for d, zp in SUBS:
    a = hashlib.sha256(open(os.path.join(dist_dir, d, zp), "rb").read()).hexdigest()
    b = hashlib.sha256(open(os.path.join(out, zp), "rb").read()).hexdigest()
    if a != b:
        bad.append(f"{d}/{zp} 与三件套同名包不同源")

if bad:
    print("❌ 独立分发包自检失败：")
    for x in bad:
        print("   - " + x)
    sys.exit(1)
print(f"✅ 独立分发包就绪：{len(infos)} 条目（全 UTF-8 标志）· 三个内层包与三件套逐字节同源")
print(f"   {dist_zip}")
PY
fi

echo ""
echo "======================================"
echo "✅ 三件套打包完成"
echo "📦 目录: $OUT"
echo "📦 汇总包: $OUT_ROOT/SDAC-$SYS_TAG-$STAMP.zip"
echo "📋 安装说明: $OUT/INSTALL.md   ｜  构建信息: $OUT/BUILD-INFO.txt"
if [ -f "$DIST_ZIP" ]; then echo "📦 独立分发包: ${DIST_ZIP}  （按角色分发：01 教师 / 02 学生 / 03 共享依赖必装）"; fi
echo "🗂  版本: 学习端 v$LB_VER ｜ 教师端 v$TA_VER"
echo "======================================"
echo "分发方式：发送 SDAC-$SYS_TAG-$STAMP.zip 给使用者，解压后按 INSTALL.md 安装。"
