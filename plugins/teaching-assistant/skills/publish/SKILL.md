---
name: publish
description: 课程包/备课包发布器。教师角色使用：将课程打包为可分发的 zip（manifest + profile + kb + tasks + specs），供学生导入。触发词：发布、打包、发布课程包、发布备课包。
---

# publish — 课程包/备课包发布器

## 何时使用

教师（MTT智能助教）说「发布」「发布课程包」「打包」时调用。将课程目录打包为**自包含 zip**（含版本号），供学生导入学习。

## 两种发布粒度

| 类型 | 内容 | 场景 |
|---|---|---|
| **课程包**（整门课） | manifest + profile + kb/ + tasks/（**学习任务清单 learning-tasks.md**）+ specs/（全部）+ **lessons/（全部已生成的交互式学习内容载体）** + materials/ + STATE | 首次分发，学生建个人学习课程 |
| **备课包**（学习任务单元） | manifest（子集）+ specs/<备课主题>.md + **lessons/<备课主题>/（该单元的交互式学习内容载体，只含 HTML）** + **tasks/learning-tasks.md**（回填的关联备课包列）+ materials/ 关联材料 | 教师按学习任务单元逐步发布 |

## 执行流程

### Step 1 · 定位与校验（打包前强制）

1. 确认课程目录 `course/<course_id>/` 存在，ROLE.md 角色为 teacher（**ROLE.md 缺失** → 按 course-init Step 4 重新生成，不询问角色；**角色非 teacher** → 拒绝发布）
2. **完整性校验**（任一失败则拒绝打包）：
   - manifest.json 存在且 `version` ≥ 1.0.0（课程已初始化）
   - **manifest.schema_version == "1.0"**（v1.5.22：自检前置——否则 schema 不兼容要等学生导入才暴露，白跑一轮分发）
   - profile.md、kb/knowledge-base.md、tasks/learning-tasks.md 存在
   - **`tasks/learning-tasks.md` 表头四列 + `LT` 前缀自检（v1.5.23）**：表头须含 `任务ID` / `任务名` / `周次` / `关联备课包` 四列，且任务行 `任务ID` 形如 `LT` + 序号——导入端按**列名**定位列索引、按 `LT` 前缀过滤行，**缺列或无前缀 → 学生端任务列表恒 0 且不报错**（静默失败）。发布前自检可提前暴露，判据见 course-schema「表头契约」
   - **「关联备课包」列取值形态自检（v1.5.43 · **只提示不阻断**）**：该列回填值须为**纯文本**，形如 `specs/<备课主题>.md`。若发现**用 Markdown 行内代码标记包裹**、或仍是**母版括号示例串** → 提示教师（`⚠️` 级提示，**不阻断发布**）：读侧虽已容错（同一归一化 + 按任务名二级兜底 + stderr 告警），但学生端会走兜底并告警，建议一并修正。**存量课程不回改**（遵取值存量豁免精神）。
   - **课程包：STATE.md 存在**（course-import 结构校验要求课程包**必含** STATE.md，漏了会导入失败）
   - 发布备课包时：目标 spec 存在且 **7 模块结构完整**（**判据见本节「7 模块完整」定义，勿按「每个模块都非空」判**）；**`tasks/learning-tasks.md` 中该任务单元的「关联备课包」列已回填**（未回填 → 学生端知识点矩阵不更新）
   - 发布课程包时：**`specs/` 下每个备课包均 7 模块完整**（同上判据；v1.5.22：课程包全量打包，不校验会把半成品 spec 一起分发）
3. **备课质量检查前置**（发布**备课包**必做；发布**课程包**见第 4 条）：
   - 按 prepare 的「备课质量检查」**全部 5 组**核验（v1.5.22：**勿只列 4 组**——第 5 组「内容与题目的机械审校与出口」v1.5.21 新增，含答案∈选项/单一正确项/题干不泄漏答案/阻断出口；**直接引 prepare 全部 5 组，不要复制清单**，避免两处漂移）
   - **核验以落盘记录为准（v1.5.23 · P9）**：先读 `STATE.md`「备课质检记录」表该主题**最新一行**——存在且 `质检结果 = 通过` → 放行；
     **「质检结果」列为枚举值**（`通过` / `不通过` / `阻断`，v1.5.38）——遇到**非枚举值**（如 `通过（补记：…）`，属 v1.5.38 前的存量写法）→ **按「以 `通过` 开头且不含 `不通过` / `阻断`」视为通过放行**，但**须提示教师**「该行含附加说明，建议规范为纯枚举值」（**不得静默拒收已过检的包**，也不得静默放过含糊值）
   - **无该主题记录 / 最新一行非「通过」** → 现场按上述 5 组核验：通过则向该表**追加一行**（`备课主题 / 通过 / 修复轮次 / 当前时间`），不通过 → **拒绝发布**，提示回到备课对应模块修改后重新检查。
     **「此前备课完成时通过过」不得作为放行依据**——无落盘记录即不可核验
4. **课程包发布的质量门（v1.5.22 新增；v1.5.23 改为可核验）**：课程包会把 `specs/` **全量**入包——发布前须确认 `specs/` 下**每个**备课包均已通过备课质量检查，**且 `STATE.md`「备课质检记录」中该主题最新一行为「通过」**（凭记忆或口头"已检查过"不可核验）；存在未过检 / 无质检记录 / 半成品 spec 时提示教师"课程包含未过检或无质检记录的备课包，建议仅发布已过检的备课包（走备课包发布）或先完成质检"（**原条文只把质量门挂在备课包上，课程包可绕过**）
5. **无需哈希校验**：打包**不计算校验和、不生成 manifest.txt**（教学分发场景传输损坏由 zip 内置 CRC-32 解压兜底 + 导入端结构/schema 校验承担，省去双端哈希计算，提升打包与导入效率）
6. **★ 教学目标写作契约机械核验（v1.5.42 · F7｜独立于第 3 条的「备课质量检查」单独把关）**——该契约（course-schema「「教学目标」写作契约」）此前**只有条文、无任何程序化实现**，结果不可审计、存量无法巡检（演练实测 F7）：
   - **发布备课包**：必须先跑 `python3 skills/prepare/scripts/spec-lint.py --course-dir course/<course_id> --topic <备课主题>`；**退出码 1 → 拒绝发布**（按脚本输出的条目提示教师回 prepare 第 4 组「学习目标一致性检查」修订后重跑）
   - **发布课程包**：改跑**全量** `--course-dir course/<course_id>`（不带 `--topic`，覆盖 `specs/` 下全部备课包）；**课程包只上报、不阻断**——与第 4 条「未过检提示」同构，存量条目不应卡住整门课的分发
   - **存量豁免由脚本自判，不得人工裁量**：判据 = 该 spec 的「学习范围与目标」段与 `publish/lesson-package/` 下**该主题最新已发布备课包**内同名 spec 的对应段**是否逐字一致**——**一致（本次未修订本节）→ 只上报、不阻断**；**不一致（本次已修订）或该主题从未发布 → 阻断**（与「命名存量豁免」「粒度不追溯」同族的「存量不清算」原则：一条新规则不得追溯性地卡死已发布、未修订的历史资产）。`--strict` 令豁免失效，供**一次性存量巡检**用
7. **★ 学习内容载体校验门禁（v1.5.47 新增 · 独立于第 3 条「备课质量检查」单独把关）**——载体离线化后，「教师端生成的内容」成为备课包的核心交付物，其机械校验必须有**可核验的落盘结论**：
   - **发布备课包 / 课程包**：先跑 `python3 skills/prepare/scripts/carrier-lint.py --course-dir course/<course_id> --topic <备课主题>`（课程包不带 `--topic`，覆盖 `lessons/` 下全部子目录）；**退出码 1（`BLOCK`）→ 拒绝发布**（按脚本输出提示教师回 prepare Step 9 定向修复后重跑）；**`--topic` 写错 → 退出码 2**，同样**拒收**（门禁类工具不得静默放行）
   - **`REPORT` → 只上报、不阻断**，但**须按来源分别转述**（v1.5.52 更正：原条文把 `REPORT` 窄定义为「存量豁免」，而脚本实现是「有 findings 且无 block 即 REPORT」→ 三类来源都判 `REPORT`）：
     | 来源 | 判据 | 转述口径 |
     |:--|:--|:--|
     | ① **存量豁免** | 该 spec 的 **⑤ 交互式动画生成规范**段与最新已发布备课包逐字一致（本次未修订） | 「本次未修订 ⑤ 段 → 存量豁免」 |
     | ② **历史载体降级** | 非「本次载体」的旧 HTML 有结构/规范问题（prepare Step 8 ② 两尺度口径） | 具名列出文件名与项数、明示**不影响本次发布** |
     | ③ **「判不出 / 未覆盖」提示** | ⑤ 无可读配置行、`--topic` 缺失时知识点未覆盖 | 具名列出、明示**判不出不判负** |
     **不得**把 ②③ 说成「存量豁免」——那会让教师以为「本次没改 ⑤ 所以无事」，而实际上旧载体结构已坏
   - **★ 存量豁免只覆盖「⑤ 派生项」（v1.5.52 修复）**：`⑤ 段未修订` 只能豁免交互密度 / 视觉风格 / A 级映射 / 载体类型不符这几类；**缺 `kb-fingerprint`、含检测控件、结构不变量、⑤ 未表态、kps 越界一律仍判 `BLOCK`**（原实现把全部 block 无差别降级 → 新载体带硬伤却因「没改 ⑤」被放行）。故 `REPORT` 不等于「载体没问题」，**逐条转述仍是义务**
   - **`STATE.md` 交叉核验**：`STATE.md`「备课质检记录」该主题**最新一行**的 `载体校验` 列应为 `PASS` / `REPORT`（`BLOCK` 时 `质检结果` 不得为 `通过`）；**降级级别**记于 `校验级别` 列——非 `full` 时须向教师转述「哪些检查项未跑」（**降级不是放行**）。**`—` = v1.5.47 立规前的存量行**（未做载体校验）→ 按**存量豁免**放行、只上报，**不得据此拒收**（存量不清算）；若该主题本次**已修订**（spec 的 ⑤ 交互式动画生成规范段有改动）→ 须先让教师回 prepare Step 9 补跑载体校验、把该行更新为 `PASS` / `REPORT`
   - **载体目录完整性**：`lessons/<备课主题>/` 须存在且**含 ≥1 个 HTML**；缺失 → **拒绝发布**并提示先跑 prepare Step 8（存量课程未重新备课 → 见第 3 条的「存量不管」口径，须**显式告知教师**该单元学生端将无内容可学）

### ★「7 模块完整」的判据（v1.5.52 立规 · 与 `prepare` Step 8 ① 同源）

> **本定义是 `publish` 侧的唯一判据**。凡本文件出现「7 模块结构完整」，一律指下面这张表，**不得**按「每个模块都必须有实内容」判——那会把**合法的空态包**判成「缺模块」并要求教师「补全」，直接推翻 `prepare` 的可选任务设计（`prepare` 明令：②④⑤⑥ 跳过/未提供均为**合法结果**，**不得**要求「补齐」）。

| 模块 | 通过条件 |
|:--|:--|
| ① 学习范围与目标 | **有实内容**（知识点表非空，每个知识点有教学目标与类型） |
| ② 权威学习材料 | **材料表** 或 **空态单句**（`教师未提供材料` 开头）**二者之一** |
| ③ 内容生成规范 | **有实内容**（表项 ①–④ 基础规范 + 表项 ⑤ 逐知识点动画决策**已表态**） |
| ④ 费曼复述 | **有规范内容** 或 **首词为 `本模块未定义` 的空态** |
| ⑤ 讨论交流 | 同 ④ |
| ⑥ 测验评价 | 同 ④ |
| ⑦ 个性化适配约束 | **有实内容**（含作用域声明 + 允许/不可个性化清单 + 冲突规则） |

> **★ 编号层级声明（v1.5.55 D4）**：本表首列 `①`–`⑦` 均指**模块**；格内出现的 `①`–`④` / `⑤` 均指**表项**（
> 即「模块 ③」的第 1–5 个表项），两者编号同形但层级不同 —— 故跨层引用一律带「模块 / 表项」限定词。
>
> **★ 反向禁令**（本表 `①`–`⑦` 均指**模块**）：**不得**把「模块 ④⑤⑥ 为空态」「模块 ② 为未提供材料」判为缺模块。**只有**「模块 ①③⑦ 无实内容」或「模块 ②④⑤⑥ 既无内容、又不带合法空态标记」才判不完整。
> **模块 ③ 的表项 ⑤ 另有机器门禁（v1.5.55 D4 加限定词）**：`carrier-lint` 对「表项 ⑤ 全表仍为母版占位行」直接判 `BLOCK`（未完成动画决策），`publish` 按 `STATE.md` 的 `载体校验 = BLOCK` **拒收** —— 故 ③ 的完整性与 ⑤ 的机器校验是**两道独立门**，缺一不可。

### Step 2 · 版本管理（动态版本，不写死）

> ⚠️ 版本号是**动态**的，由发布时的课程状态决定，提醒中不得写死具体版本。

- **版本号按包类型分别确定（v1.5.23 立规 · 单一事实源 = course-schema「版本号取值与比较」）**——**备课包版本与课程版本解耦**：
  - **课程包** → 读 `manifest.version`：**首次发布** = 当前版本（课程创建完成时为 1.0.0）；**修订后重发** = 当前版本次版本 +1（如 1.1.0）——教师修改过课程内容（profile/kb/tasks/specs/STATE）后发布即升版本
  - **备课包** → 读 `manifest.spec_versions[<备课主题>]`（**该备课包独立版本序列**）：首次 = `1.0.0`；修订后重发 = 次版本 +1（如 1.1.0）。**只改这一个学习单元时只递增它，不推高课程 `version`**（P2：否则学生先导入新课程包、再导入此前发布的备课包，会被「已是最新版本」**静默拒收**，该单元永远同步不到学生端）
- zip 文件名 = 版本号 + 发布时间戳：课程包 `<课程名>-v<版本>-<YYYYMMDD-HHMMSS>.zip`（如 `python-programming-v1.0.0-20260814-211710.zip`）；备课包 `<备课主题>-v<spec 版本>-<YYYYMMDD-HHMMSS>.zip`（版本段用**该备课包的 spec 版本**，不用课程版本）。时间戳取发布瞬间的日期时间（`date +%Y%m%d-%H%M%S`），同版本重复发布也可按时间区分
- **更新 manifest（v1.5.41 · F9｜★ 顺序铁律：必须在「Step 3 打包」之前完成）**——导入端门禁读的是**包内** manifest，若先打包后回写，包内版本**恒滞后一位**（实测 v1.2.0 的包内是 1.1.0）→ 学生端命中「已是最新版本」而**静默拒收本次更新**：
  - **课程包** → 更新 `version` / `updated_at` / **`specs`（= **已发布**主题清单 = `set(spec_versions.keys())`，派生字段，2026-10-29 修正）**，使课程包版本与课程内容版本一致
  - **备课包** → 更新 `spec_versions[<备课主题>]` = 本次 spec 版本 + **`specs` 重算为 `set(spec_versions.keys())`**（含本次主题）+ `updated_at`（**不动 `version`**）；**本地 STATE「已备课未发布」同步回写**（不阻断发布）
  - **回写落盘后再执行 Step 3**；Step 3 的两段示例代码已把「先回写 → 再打包 → 再产物自检」写死，照抄即可，**勿拆开分步执行**
- 更新 STATE.md「已发布版本」= 本次发布版本号（课程包与 manifest.version 同步；备课包记 `<备课主题> v<spec 版本>`，供课程状态追踪）

### Step 3 · 打包（发布到 publish/ 目录，课程包/备课包分目录存放）

> 发布产物统一放在课程目录下的 `publish/` 目录，按包类型分子目录；zip 文件名 = 版本号 + 发布时间戳（`YYYYMMDD-HHMMSS`）。**统一用 Python zipfile 打包**——Python 3 zipfile 写入非 ASCII 文件名时**自动设置 UTF-8 flag（0x0800）**，中文课程名/备课主题/知识点文件名跨 Windows/macOS/Linux 正确解压（**不用 macOS `zip` 命令——其中文文件名缺 UTF-8 flag，Windows 解压会乱码**）。
>
> **★ 产物自检（v1.5.41 · F9）：两种包都必做**——打包完成后**解包读包内 manifest**，断言「包内版本 == zip 文件名版本段」（课程包读 `version`、备课包读 `spec_version`）；不等即**删产物 + 幂等回退 manifest** 后重跑。**动因**：门禁字段在包内，先打包后回写会让包内版本恒滞后一位，学生端静默拒收且双端版本标签永久错位。两段示例代码已内置该自检，**勿省**。

- 发布目录结构：
  ```
  course/<course_id>/publish/
  ├── course-package/      # 课程包
  └── lesson-package/      # 备课包
  ```

1. 课程包：`cd course/<course_id> && mkdir -p publish/course-package`，在课程根目录打包到 `publish/course-package/`（**排除** students/ 目录——学生数据属私有；**排除 ROLE.md**——角色声明由各端本地自动生成，随包分发会把教师角色带到学生端；**v1.5.40 加固**——另排除 `publish/`（发布产物）、`workbench/`（教师侧工作台基础设施，学习端全库零引用）与**全部点目录 / 点文件**——`.archive/` 历史归档、`.console-tables.json` 工作台配置、`.DS_Store` 系统文件）。**v1.5.41 · F9：示例把「先回写 manifest → 再打包 → 再产物自检」的次序写死，整段照抄执行，勿拆开**：
   ```bash
   cd course/<course_id>
   python3 - <<'PY'
   import zipfile, os, json, re, datetime

   def safe_name(s):   # 文件名安全化（课程名含路径非法字符会落成子目录/解压异常）
       return re.sub(r'[/\\:*?"<>|\x00-\x1f]', "-", s.strip()).strip() or "未命名"

   def bump(v):        # 次版本 +1（按 . 分段取整数，禁字符串比较）；与备课包同一实现
       nums = [int(x) for x in re.findall(r"\d+", str(v or "0.0.0"))[:3]]
       nums = (nums + [0, 0, 0])[:3]
       return f"{nums[0]}.{nums[1] + 1}.0"

   def bump_course(v):  # 课程包：首次发布 = 当前版本（课程创建完成即 1.0.0）；修订后重发 = 次版本 +1
       return "1.0.0" if str(v or "") == "1.0.0" else bump(v)

   m = json.load(open("manifest.json", encoding="utf-8"))
   old = (m.get("version", "1.0.0"), m.get("updated_at"), sorted(m.get("specs") or []))
   course_name = m.get("course_name") or os.path.basename(os.getcwd())

   # ① 先回写 manifest（**务必在打包之前**）：version 是导入端门禁字段，必须在包内就是新值
   m["version"] = bump_course(old[0])
   m["updated_at"] = datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()
   # ★ 2026-10-29 口径修正（F10 不变式对齐）：manifest.specs = **已发布**主题清单，
   #   恒等于 set(manifest.spec_versions.keys())（单一事实源 = spec_versions，specs 是派生）。
   #   修复前 = 「set(specs) | specs/ 目录全量」，会把**已备课未发布**的主题并进来 →
   #   破坏 course-schema:337 的不变式 set(specs) == set(spec_versions.keys())。
   #   「已备课未发布」不再混进 specs，而是回写到 STATE「已备课未发布」（派生字段、非判定依据）。
   m["specs"] = sorted((m.get("spec_versions") or {}).keys())
   on_disk = {os.path.splitext(f)[0] for f in os.listdir("specs") if f.endswith(".md")} if os.path.isdir("specs") else set()
   published = set((m.get("spec_versions") or {}).keys())
   unpublished = sorted(on_disk - published)
   # 回写 STATE「已备课未发布」（幂等 · 只改单行 · 失败不阻断发布）
   try:
       if os.path.isfile("STATE.md"):
           _st = open("STATE.md", encoding="utf-8").read()
           _val = "、".join(unpublished) if unpublished else "无"
           _new = re.sub(r"^- \*\*已备课未发布\*\*：.*$",
                        "- **已备课未发布**：" + _val, _st, count=1, flags=re.M)
           if _new != _st:
               open("STATE.md", "w", encoding="utf-8").write(_new)
   except Exception as _e:
       print("⚠️ STATE「已备课未发布」回写跳过（不阻断发布）：%s" % _e)
   print("📋 manifest.specs（已发布 %d）＝ %s" % (len(m["specs"]), m["specs"]))
   print("📋 已备课未发布（%d）＝ %s" % (len(unpublished), unpublished or "无"))
   with open("manifest.json", "w", encoding="utf-8") as fh:
       json.dump(m, fh, ensure_ascii=False, indent=2)

   stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
   out = "publish/course-package/%s-v%s-%s.zip" % (safe_name(course_name), m["version"], stamp)
   os.makedirs(os.path.dirname(out), exist_ok=True)

   # ② 打包
   with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
       for root, dirs, files in os.walk("."):
           # v1.5.40：点目录**一律**排除——原实现只枚举 students/publish，`.archive/` 的 68 项学生归档
           # 数据被整包带入（与「学生数据属私有」相悖）；workbench/ 为教师侧基础设施、学习端零引用
           dirs[:] = [d for d in dirs if d not in ("students", "publish", "workbench") and not d.startswith(".")]
           for f in files:
               # 排除 ROLE.md（角色声明各端本地生成）与**全部点文件**（.DS_Store / .console-tables.json）
               if f == "ROLE.md" or f.startswith("."): continue
               p = os.path.join(root, f)
               z.write(p, os.path.relpath(p, "."))                  # 相对路径入包

   # ③ 产物自检（v1.5.41 · F9）：解包读 manifest.version，断言 == 文件名版本段
   with zipfile.ZipFile(out) as z:
       inner = json.loads(z.read("manifest.json").decode("utf-8"))
   ver_file = re.search(r"-v([0-9][0-9.]*)-[0-9]{8}-[0-9]{6}\.zip$", os.path.basename(out)).group(1)
   if inner.get("version") != ver_file:
       os.unlink(out)                                            # 删半成品，不留双轨状态
       m["version"], m["updated_at"], m["specs"] = old            # 幂等回退（打包前的值）
       with open("manifest.json", "w", encoding="utf-8") as fh:
           json.dump(m, fh, ensure_ascii=False, indent=2)
       raise SystemExit("❌ 课程包版本自检失败：文件名 %s ≠ 包内 %s —— 已删除产物并回退 manifest，请重跑"
                        % (ver_file, inner.get("version")))
   print("课程包版本", m["version"], "| 自检通过（文件名 = 包内 = %s）" % ver_file)
   PY
   ```
2. 备课包：`cd course/<course_id> && mkdir -p publish/lesson-package`，打包子集到 `publish/lesson-package/`（**必须含 manifest 子集**——course-import 结构校验要求备课包含 manifest，缺则导入失败；manifest 子集 = 课程 manifest 精简版，`specs` 只列本次备课主题；**必须含 tasks/learning-tasks.md**——教师备课回填的「关联备课包」列随包同步，学生重新导入后任务详情知识点矩阵/关联备课包即时更新）：
   ```bash
   cd course/<course_id>
   python3 - <<'PY'
   import zipfile, os, json, re, tempfile, datetime
   topic = "<备课主题>"
   stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")

   def safe_name(s):   # v1.5.23 P8：备课主题含路径非法字符会落成子目录（导入端按顶层扫描 → 材料丢失）
       return re.sub(r'[/\\:*?"<>|\x00-\x1f]', "-", s.strip()).strip() or "未命名"

   def bump(v):        # 首次 = 1.0.0；此后次版本 +1（按 . 分段取整数，禁字符串比较）
       nums = [int(x) for x in re.findall(r"\d+", str(v or "0.0.0"))[:3]] or [0]
       nums = (nums + [0, 0, 0])[:3]
       if nums == [0, 0, 0]:
           return "1.0.0"                       # 首次发布
       return f"{nums[0]}.{nums[1] + 1}.0"      # 修订后重发

   with open("manifest.json", encoding="utf-8") as fh:
       m = json.load(fh)
   spec_ver = bump((m.get("spec_versions") or {}).get(topic, "0.0.0"))   # 备课包独立版本
   m["specs"] = [topic]            # 子集：只列本次备课主题
   m["spec_version"] = spec_ver    # v1.5.23：导入端门禁读此字段（缺则导入端跳过门禁）
   m["spec_topic"] = topic
   m["version"] = m.get("version", "1.0.0")   # 课程版本，仅供展示、不参与门禁
   fd, tmp = tempfile.mkstemp(suffix=".json")  # P15：不写死 /tmp
   os.close(fd)
   with open(tmp, "w", encoding="utf-8") as fh:
       json.dump(m, fh, ensure_ascii=False, indent=2)
   out = "publish/lesson-package/%s-v%s-%s.zip" % (safe_name(topic), spec_ver, stamp)
   os.makedirs(os.path.dirname(out), exist_ok=True)
   # P14：优先只打本备课包引用到的材料（从 spec 正文提取 materials/ 相对路径）
   spec_txt = ""
   if os.path.exists(f"specs/{topic}.md"):
       spec_txt = open(f"specs/{topic}.md", encoding="utf-8").read()
   refs = sorted(set(re.findall(r"materials/[A-Za-z0-9_\u4e00-\u9fff/.-]+", spec_txt)))
   with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
       z.write(tmp, "manifest.json")           # 子集 manifest（以 manifest.json 名入包）
       for p in [f"specs/{topic}.md", "tasks/learning-tasks.md"]:
           if os.path.exists(p):
               z.write(p)
       # ★ v1.5.47：备课包**显式加入**教师端载体目录（lessons/<备课主题>/，只含 HTML）
       #   动因：原实现的材料清单只按 spec 正文里的 `materials/` 正则提取——新目录不在其中，
       #   不显式加进来 → **包内没有载体** → 学生端「材料区一项都没有」且不报错（静默失败）。
       CDIR = f"lessons/{topic}"
       carrier_on_disk = []
       if os.path.isdir(CDIR):
           for root, dirs, files in os.walk(CDIR):
               dirs[:] = [d for d in dirs if not d.startswith(".")]
               for f in sorted(files):
                   if f.startswith(".") or not f.endswith(".html"):
                       continue
                   z.write(os.path.join(root, f))
                   carrier_on_disk.append(os.path.relpath(os.path.join(root, f), "."))
       else:
           print(f"⚠ 未找到 {CDIR}/ —— 本备课包不含学习内容载体（学生端将无内容可学）；"
                 f"请先跑 prepare Step 8 生成载体")
       if refs:
           for p in refs:
               if os.path.exists(p):
                   z.write(p)
       elif os.path.isdir("materials"):        # 判不出关联材料 → 全量并提示
           print("⚠ 未能从备课包判定关联材料，本包含 materials/ 全量")
           for root, dirs, files in os.walk("materials"):
               for f in files:
                   if f.startswith("."): continue        # v1.5.40：点文件一律排除（原仅排 .DS_Store）
                   z.write(os.path.join(root, f))
   os.unlink(tmp)

   # ② 产物自检（v1.5.41 · F9）：解包读 manifest.spec_version，断言 == 文件名版本段 == 本次 spec 版本
   with zipfile.ZipFile(out) as z:
       inner = json.loads(z.read("manifest.json").decode("utf-8"))
   ver_file = re.search(r"-v([0-9][0-9.]*)-[0-9]{8}-[0-9]{6}\.zip$", os.path.basename(out)).group(1)
   assert inner.get("spec_version") == spec_ver == ver_file, (
       "❌ 备课包版本自检失败：文件名 %s ｜ 包内 spec_version %s ｜ 本次 %s"
       % (ver_file, inner.get("spec_version"), spec_ver))

   # ②b 载体产物自检（v1.5.47）：包内 lessons/<主题>/*.html 数 == 磁盘上该目录的 .html 数
   with zipfile.ZipFile(out) as z:
       inner_carriers = sorted(n for n in z.namelist()
                               if n.startswith(f"lessons/{topic}/") and n.endswith(".html"))
   assert len(inner_carriers) == len(carrier_on_disk), (
       "❌ 载体产物自检失败：包内 %d 个 HTML ≠ 磁盘 %d 个 —— 已删除产物，请重跑"
       % (len(inner_carriers), len(carrier_on_disk)))
   print("载体自检通过：包内 %d 个 HTML == 磁盘 %d 个" % (len(inner_carriers), len(carrier_on_disk)))

   # ③ 回写本地 manifest：使 spec_versions[<主题>] 与包内版本一致（供下次递增与导入端比对）
   with open("manifest.json", encoding="utf-8") as fh:
       m2 = json.load(fh)
   m2.setdefault("spec_versions", {})[topic] = spec_ver
   # ★ 2026-10-29 口径修正（同课程包）：manifest.specs = **已发布**主题清单，
   #   恒等于 set(spec_versions.keys())（spec_versions 是单一事实源）。
   #   修复前并入了 specs/ 目录全量 → 「已备课未发布」混进 specs、破坏 F10 不变式。
   m2["specs"] = sorted((m2.get("spec_versions") or {}).keys())
   m2["updated_at"] = datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()
   _on_disk = {os.path.splitext(f)[0] for f in os.listdir("specs") if f.endswith(".md")} if os.path.isdir("specs") else set()
   _unpub = sorted(_on_disk - set((m2.get("spec_versions") or {}).keys()))
   print("📋 manifest.specs（已发布 %d）＝ %s" % (len(m2["specs"]), m2["specs"]))
   print("📋 已备课未发布（%d）＝ %s" % (len(_unpub), _unpub or "无"))
   try:                                        # 本包不含 STATE，但本地 STATE 须同步可见
       if os.path.isfile("STATE.md"):
           _st = open("STATE.md", encoding="utf-8").read()
           _val = "、".join(_unpub) if _unpub else "无"
           _new = re.sub(r"^- \*\*已备课未发布\*\*：.*$",
                        "- **已备课未发布**：" + _val, _st, count=1, flags=re.M)
           if _new != _st:
               open("STATE.md", "w", encoding="utf-8").write(_new)
   except Exception as _e:
       print("⚠️ STATE「已备课未发布」回写跳过（不阻断发布）：%s" % _e)
   with open("manifest.json", "w", encoding="utf-8") as fh:
       json.dump(m2, fh, ensure_ascii=False, indent=2)
   print("备课包版本", topic, spec_ver, "| 自检通过（文件名 = 包内 = %s）" % ver_file)
   PY
   ```

### Step 3.5 · 资料库保存（存进**本课的资料库课程目录**，拿稳定链接给学生）

> 教师发布后把包保存到资料库（WorkBuddy 原生 drive 网盘），把**资料库链接**给学生；学生端 course-import 支持按链接取包导入（课程包走课程初始化、备课包走单元导入，结构校验自动区分）。**默认执行，失败降级不阻断发布**（资料库不可用时保留本地 zip 路径走原分发）。
>
> **★ 落地位置 = 本课的「资料库课程目录」（v1.5.79 · 两类包同一目录）**：该目录 = `course-init` Step 8 为本课创建的教学工作台目录（唯一名 `X` / `X-2`…，内含 6 张表 + 1 个工作台页面）。**课程包与备课包都放进这个目录**，靠 N1 云文件名区分类型——**不得**再建 `课程包/<课程名>/`、`备课包/<课程名>/` 这类平行目录，**不得**落到「我的文档」根或空间根。单一事实源 = `course/<course_id>/.console-tables.json` 的 `_meta.folder_name` / `_meta.folder_node_id`。

**为什么以前没进目录**（v1.5.79 修正）：旧条文上传时只调 `upload_drive_file.py <path>`，**不带 `--space-id` / `--parent-id`**，而后端语义是「不传 parent → 落空间根；不传 space → 落我的文档」；旧条文第 1 步更写着「（可跳过 → 默认「我的文档」）」，把"不进目录"合法化了。**这是两类包共有的缺口，不是备课包独有。**

#### S0 · 读目录上下文

```bash
python3 -c "import json;d=json.load(open('course/<course_id>/.console-tables.json',encoding='utf-8'));print(d['_meta'].get('folder_name',''),d['_meta'].get('folder_node_id',''))"
```

- 拿到 `folder_name`（唯一名）与 `folder_node_id`
- 有 id → `space_api.py space.workspace.node-info --token-stdin --node-id <folder_node_id>` 取 `data.node.spaceId` → **`space_id`**（上传必填，与 `parent_id` 成对出现）
- 文件不存在或 `_meta` 缺字段 → 进 S1

#### S1 · 解析并修复目录（三级，**必须走其中一条**）

| 级 | 条件 | 动作 |
|:--:|---|---|
| ① | `folder_node_id` 有值 | **直用**（再 `node-info` 校验节点存在且 `nodeKind=folder`；失效 → 降②） |
| ② | 无 id，但有 `folder_name` | `space.workspace.list-node` 列空间顶层 → **逐字相等**同名目录 → 复用其 id → 回写（见 S1-回写） |
| ③ | id 与同名目录都没有 | `manage/create_folder.py --title "<唯一名>" [--space-id <sp>]` 新建 → 得 id → 回写 |

- **唯一名取值**：`folder_name` 有值就用它；没有则用**真实课程名去空格**（同名课程由 `build_workbench.py name --base … --taken '<顶层标题 JSON>'` 递增为 `-2`、`-3`，语义＝同名第 n 门课，**不是版本号**）
- **S1-回写**：`python3 <course-init>/scripts/build_workbench.py set-folder --course-dir course/<course_id> --folder-name "<唯一名>" --folder-node-id <id>`
  —— `set-folder` **只改这两个键**（其余 6 表 ID / 页面 / 发布链接原样保留，幂等）；**不要用 `config` 回写**：它要求 6 表 ID 全齐、且全量重写，漏传 `--tables-filed` 会把「已确认在目录内」静默擦成 `None`
- **★ 工作空间隔离**：目录一律以**本课课程名**为界。逐字比对课程名，**不得**把本课的包存进别的课程目录（同族约束见 `course-init` Step 8「只认本课节点」）
- 三级全失败 → **降级到空间根，且必须显式告警**「本次未落入课程目录：<原因>」，**不得静默**

#### S2 · 本地 zip（不变）

`course/<course_id>/publish/course-package/` ｜ `publish/lesson-package/`——本地产物路径不动。

#### S3 · 封装 `.lesson`（不变）

资料库按扩展名路由：**`.zip` 会被当作在线 page 拒收（实测）**，须先复制为 **`.lesson`**（内容不变、仅换扩展名）。云文件名按 N1：

- 课程包：`课程包_<课程名>_v<版本>.lesson`
- 备课包：`备课包_<课程名>_<备课主题>_v<版本>.lesson`

**命名强制**：本地 `.lesson` 文件名就用 N1 全名（`cp` 时按规则命名），上传**不要**再用 `--file-name` 另起名——服务端取本地文件名，云端名必然正确。

#### S4 · 上传（**必须带目录参数**）

```bash
python3 <library>/drive/upload_drive_file.py <xxx.lesson 绝对路径> \
    --space-id <space_id> --parent-id <folder_node_id>
```

- **`--space-id` 与 `--parent-id` 必须成对传入**（只传 parent 后端无法定位）；**禁止**省略两者直接上传——那等于落「我的文档」根
- **首次发布 → 不带 `--node-id`（新建节点）**；**修订再发布 → 带 `--node-id <原节点>` 替换上传**（同节点同链接，学生链接不变、内容更新）。替换键：课程包按「课程名」、备课包按「课程名+备课主题」
- 成功输出 `KS_DRIVE_UPLOAD_OK <json>`，取 `node_block_id` 与链接（`/space/d/{id}` 或 `workbuddy.link/p/{id}`）
- **归属自检**：`space.workspace.node-info --node-id <node_block_id>` 断言其 parent == `folder_node_id`；不符 → 按替换/移动修正（`space.workspace.move-node`），仍不符 → 记降级并告警

#### S5 · 记录（写 `STATE.md`「发布记录」）

写入：包类型 / 课程名 / 备课主题（备课包）/ 版本 / 时间戳 / **资料库目录名** / **目录节点 id** / **文件节点 id** / 链接。课程包与备课包**各记最新一行**，便于下次发布定位替换节点。

#### S6 · 降级（不阻断发布）

资料库不可用（未登录 / 鉴权失败 / 建目录失败 / 上传失败 / 归属校验不符）→ 提示「资料库暂不可用或未落入课程目录，保留本地 zip：{本地路径}，可手动上传后把链接发给学生」，**发布照常完成**（zip 已生成）。降级时**必须**给出具体原因，不得只说「已保存」。

#### 告知教师（四行固定形态）

> ✅ **已保存到资料库**
> 📁 **资料库目录**：`<唯一名>`（本课课程目录，课程包与备课包都放这里）
> 🔗 **{课程包｜备课包}链接**：`</space/d/{id} 或 workbuddy.link/p/{id}>`
> 📤 **分发**：把链接发给学生（课程包：学生说「用链接导入课程《课程名》」；备课包：学生说「用链接导入《备课主题》」）——若目录不在共享空间/团队空间，请确认分享后学生可访问

> **存量说明（不迁移）**：历史发布若已落在 `课程包/`、`备课包/` 平行目录或「我的文档」根，**文件不删、不自动移动**；本条只约束**本次及之后**的发布。需要归位可手工移动，或下次发布时按 S4 的替换键重建节点。

### Step 3.6 · 同步课程教学管理工作台（v1.5.28 新增）

> 发布后把包的**资料库链接与版本**自动写进「课程教学管理工作台」的表——教师在网页工作台里看到的课程包/备课包链接始终是最新的，**无需手工维护**。**默认执行，失败不阻断发布。**

- **表配置来源（v1.5.42 起**只认课程级**）**：**只读** `course/<course_id>/.console-tables.json`（由 `course-init` Step 8 创建本课工作台时写入，含 6 个表 ID + 页面节点 + 发布链接）。**★ 已移除「向上逐级找工作区 `.workbuddy/console-tables.json`」的跨课程兜底（v1.5.42 · 工作空间隔离 D3）**——该兜底会在本课未建工作台时把**别的课程**的表配置拿来用，把本课的包链接写进**其他课程的工作台**（实测踩过：课程名不符时改写别的课程）。**本课配置缺失 → 直接跳过同步**（按「何时跳过」处理，不阻断发布）
- **何时跳过**：本课 `.console-tables.json` 不存在 → 静默跳过，不发提示（说明本课未建工作台；提示教师可让 course-init 重跑 Step 8）。**不得改读其他课程的配置**（v1.5.42 · 工作空间隔离：跨课程兜底已废止，跳过是唯一正确行为）
- **调用**（在 Step 3.5 拿到资料库链接之后）：
  ```
  python3 <本技能目录>/scripts/sync_console.py --course-dir <课程目录> --kind course --link <课程包资料库链接>
  python3 <本技能目录>/scripts/sync_console.py --course-dir <课程目录> --kind lesson --topic <备课主题> --link <备课包资料库链接>
  ```
- **写入规则**：
  - 课程包 → 「课程信息」表，按**课程名称**匹配（归一化后相等也算同一条；匹配不到则新增），更新 `课程包链接` / `课程包版本` / `更新时间`
  - 备课包 → 「学习单元」表，先查 `tasks/learning-tasks.md` 的「关联备课包」列把主题映射到 **LT 单元号**，按 `单元号` 匹配（再退回 `单元名称`），更新 `备课包链接` / `备课包版本` / `发布时间`
- **幂等**：修订重发布**只更新同一行，不新增**；匹配不到就新增一行——**绝不回退到"表中唯一一条记录"**（那会在课程名不符时改写别的课程，实测踩过）
- **链接为空时不覆盖**：资料库降级（未拿到链接）时只写版本与时间，保留原有链接，避免把已发布链接擦掉
- **不阻断**：未配置表 / 资料库不可用 / 写表失败 → 打印警告并跳过（退出码 0），发布照常完成；Step 4 输出中附一句"工作台未同步（原因）"
- 脚本输出单行 JSON 摘要（`ok` / `action` / `matched_by` / `record_id` / `note`），供核验

### Step 4 · 输出

> ✅ **发布完成**
> 📦 **本地**：`course/<course_id>/publish/<course-package|lesson-package>/<文件名>-v<版本>-<时间戳>.zip`
> 📁 **资料库目录**：`<唯一名>`（本课课程目录；**未落入目录时此行必须写明原因**，不得省略）
> 🔗 **资料库共享链接**：{workbuddy.link/p/{id} 或 /space/d/{id}（资料库保存成功时显示；未保存 → 提示"未保存到资料库，请发本地 zip"）}
> 📋 **内容**：profile + kb + tasks + specs([N] 备课包) + lessons([N] 学习内容载体) + STATE
>
> ➡️ **下一步**：把共享链接发给学生（见 Step 5，必做分发动作）

### Step 5 · 把共享链接发给学生（必做分发动作）

> 发布后**必须把 🔗 共享链接地址发给学生**——学生凭该链接获得课程包/备课包（教师免传文件）；本地 zip 作为资料库不可用时的兜底分发。

1. **先发【教学工作台链接】——它是学生的第一入口**（v1.5.30）：
   本课工作台的链接存在 `course/<course_id>/.console-tables.json` 的 `_meta.publish_url`（由 course-init Step 8 创建并发布）。
   学生打开 → 「注册」→ 你在工作台「注册审核」通过 → 登录后即可**从工作台自己复制课程包/备课包指令**。
   **工作台链接必须先于学伴使用发给学生**——学生要在导入课程之前从工作台取到课程包链接。
2. **再发【包链接】**（可选：学生已能自己从工作台复制，教师逐个转述只是备用路径），并注明包类型与学生操作话术：
   - **课程包链接** → 告知学生说「**根据课程包（<链接>）初始化数智课程**」（首次课程初始化）
   - **备课包链接** → 告知学生说「**根据备课包（<链接>）开始学习**」（学习单元导入/更新）
   - **与工作台一致（v1.5.28）**：学生若在「课程教学管理工作台」点「复制」，得到的就是上面这两种**标准指令**（工作台按同一格式构造，复制后还会弹窗说明怎么用）；教师口头引导学生时请用同一句式，**不要再用旧话术**「用链接导入课程《…》」，以免学生两端听到不同说法
3. **发送前确认可访问**：链接对应文件在教师「我的文档」→ 需先分享（设"链接可读"）或移入共享/团队空间，否则学生打开无权限
4. **学生反馈"链接打不开/无权限"** → 检查分享状态；确认已分享仍异常 → **重新发布**（版本 +1，替换资料库同节点、链接不变）后把同一链接再发学生，或直接发本地 zip

**发给学生的消息示例**：

> 📚 **先打开课程工作台**（本课的学习入口）：
> 🖥 **工作台**：<工作台共享链接>
> 打开后点「注册」→ 填用户名/姓名/学号/班级/密码 → 等我在工作台审核通过 → 登录
>
> 登录后你会看到：
> · 顶栏 **课程包** 的「复制」按钮 → 复制得到「根据课程包（<链接>）初始化数智课程」
> · 左树每个单元 **备课包** 的「复制」按钮 → 复制得到「根据备课包（<链接>）开始学习」
>
> 🔁 **用法**：打开MTT智能学伴 → 把上面复制的那句话**粘贴**进去 → 学伴据此完成初始化/开始学习
> （若链接打不开，告诉我，我会重新分享。）
>
> 📄 **导入后先学内容**：本单元的学习内容已由我在备课时生成并随包发布——导入后学伴会提示你先完成**交互式学习内容**（在任务页「学习成果 / 学习材料」区点「在本页打开」）；学完后输入「**开始学习任务**」即可进入任务流程。

## 输出规范

- 排除 students/（学生隐私）、publish/（发布产物）、workbench/（教师侧基础设施）与**全部点目录 / 点文件**（`.archive/`、`.console-tables.json`、`.DS_Store` 等）——点目录曾整体入包（v1.5.40 加固，演练实测）
- 备课包必须包含对应 spec 的 7 模块完整结构——**判据见本节「7 模块完整」定义**；**未通过**才提示补全，**通过而模块为空态属正常，不得提示「补全」**
- 版本号严格递增：**课程包递增 `version`、备课包递增 `spec_versions[<主题>]`**（两套序列各自独立，禁止互相推高）；zip 文件名带版本 + 时间戳（课程包 `<课程名>-v1.1.0-<YYYYMMDD-HHMMSS>.zip`；备课包 `<备课主题>-v1.1.0-<YYYYMMDD-HHMMSS>.zip`，版本段为 spec 版本）
- **版本一致性自检（v1.5.41 · F9）**：产物 zip 的**文件名版本段必须等于包内 manifest 的版本字段**（课程包 = `version`、备课包 = `spec_version`）；不等即视为发布失败（删产物 + 回退 manifest 后重跑），**禁止"编辑态已升版、包内仍旧版"的双轨状态**
- **`manifest.specs` = 已发布主题清单（2026-10-29 修正 · 原为「已备课主题清单」）**：两个包回写时都**重算为 `set(spec_versions.keys())`**——`spec_versions` 是单一事实源，`specs` 是派生字段，**不再与 `specs/` 目录取并集**（并入会把「已备课未发布」混进来，破坏 `set(specs) == set(spec_versions.keys())` 不变式）。该字段**不是**发布不可触碰的教学内容（教学内容指 `profile.md` / `kb/` / `tasks/` / `specs/*.md` / `lessons/*.html` 这些**文件**）
> - **「已备课未发布」去哪看**：不再进 `manifest.specs`，而是由 publish 回写到 `STATE.md` 的 **「已备课未发布」** 字段（= `specs/` 目录 − `spec_versions` 键集，**派生字段、非任何判定依据**）；脚本回写**失败不阻断发布**
- **学习内容载体随包分发（v1.5.47）**：备课包**显式加入** `lessons/<备课主题>/`（只含 HTML）；课程包经 `os.walk` 自动带上 `lessons/`（**不在排除清单内**）。打包后**必做载体产物自检**（包内 `.html` 数 == 磁盘数），与版本自检并列。**动因**：原材料清单只按 spec 正文的 `materials/` 正则提取 → 新目录不入包 → 学生端材料区**一项都没有且不报错**（静默失败）
- **载体校验门禁结论必须落在发布记录里（v1.5.47）**：`carrier-lint.py` **退出码 1 → 拒绝发布**；`REPORT`（存量豁免）须向教师转述；**降级级别非 `full` 时须明示未验证项**（**降级不是放行**）
- **教学目标机械核验结论必须落在发布记录里（v1.5.42 · F7）**：备课包发布前 `spec-lint.py --topic` **必须退出码 0**；课程包全量核验的**存量上报条目须逐条向教师转述**，**不得静默略过**（脚本输出即凭证）

## 注意事项

- 发布不改**教学内容文件**（`profile.md` / `kb/` / `tasks/` / `specs/*.md` 一律不动），只做打包快照；**manifest 版本号、`manifest.specs`（已发布主题清单）与 STATE.md「已发布版本」属发布元数据**，按包类型回写（课程包写 `version` + 重算 `specs`；备课包写 `spec_versions[<主题>]` + 重算 `specs`）——**v1.5.41 · F10 修正**：原条文曾把 `specs` 与教学内容并列、声明为发布不可触碰的字段，与 `course-schema` 的 `"specs"` 字段注释「备课后由 publish 更新」**互相冲突**（实测导致 `manifest.specs` 少一个已备课主题、L3 数据契约回归翻红），现统一到 course-schema 口径：**字段回写、文件不动**
- 学生导入时做**结构校验**（zip 含关键文件 + manifest.schema_version 一致），**无需哈希校验**；zip 传输损坏由 zip 内置 CRC-32 解压兜底检测
- 教师修订备课包后需重新发布（版本 +1），学生重新导入获得更新
- **教学目标写作契约是准入门禁、不是建议（v1.5.42 · F7）**：`specs/<主题>.md` 的**各知识点「教学目标」**必须通过 `spec-lint.py`；**不得以「内容质量整体尚可」为由放行不合格条目**（契约以**分句**为判定单位；词表与判据只认 course-schema）
- 课程包/备课包 zip 均发布到 `publish/` 目录（`course-package/`、`lesson-package/` 分目录存放），为分发副本，源目录是权威版本
- **云端落地位置（v1.5.79）**：两类包**都进本课的资料库课程目录**（`_meta.folder_node_id`），上传必须带 `--space-id` + `--parent-id`；**禁止**落到「我的文档」根或空间根，**禁止**另建 `课程包/`、`备课包/` 平行目录。目录 id 缺失时按 Step 3.5 S1 三级解析自动修复回写（`build_workbench.py set-folder`，只改目录两键）
- **常见现象对照**：① 文件出现在「我的文档」根 → 上传没带 `--parent-id`（或 `--space-id`）② 出现在空间根 → 带了 space 但没带 parent ③ 每次发布目录多一个 `-2`/`-3` → 命中 S1 第 ③ 级而非复用，检查 `folder_node_id` 是否已回写 ④ 学生打开链接内容没变 → 修订时没带 `--node-id`，新建了节点而非替换
- **★ 发布全程限定在本课工作空间内（v1.5.42 · 单一事实源 = 内核 `role-access.md`「五、工作空间隔离」）**：产物落 `course/<course_id>/publish/`、资料库目录以本课课程名为界、工作台表配置只读 `course/<course_id>/.console-tables.json`（**禁向上找工作区兜底**）——**禁止读 / 写其他 `course/<other_id>/` 的任何内容**，**禁止把其他课程的包链接、单元、术语写进本课的工作台表与发布记录**。本课配置 / 内容缺失 → **报缺并跳过**（不阻断发布），**不得**从别的课程取一份凑上
