#!/usr/bin/env python3
"""
个人学习工作台生成引擎（Learning Workspace）
三种模式：
  - 课程框架（默认）：course/<course_id>/students/<学号>/learning-workspace.html
    每学生一个、固定路径覆盖更新——课程总览入口：学习任务列表（学习日历主轴，
    任务卡=周次/任务名/知识点数/进度条，链接任务详情；无学习任务清单时回退学习会话列表）
    + 知识点掌握度总览 + 学习成果汇总 + 碎片式学习。
  - 学习任务详情（--task <任务ID> / all）：students/<学号>/LT<序号>.html
    一次学习任务单元（教学周）的详细工作台：任务信息 + 知识点掌握度矩阵
    （已掌握/初步达成/学习中/未开始/待备课）+ 进度 + 报告 + 推进该任务的会话记录入口；
    --task all 一键刷新全部任务详情（学习完成/报告生成后调用）。
  - 会话工作台（--session <会话文件名>）：students/<学号>/sessions/<会话同名>.html
    每次主题学习会话一个（不覆盖），以任务链为主轴：任务卡承载进度 + 掌握度 +
    任务级总结 + 学习成果；底部补充掌握度概览、成果、本会话学习日志。

用法：
  generate_workspace.py <课程目录> <学号>                          # 课程框架
  generate_workspace.py <课程目录> <学号> --task <任务ID>          # 学习任务详情
  generate_workspace.py <课程目录> <学号> --task all               # 刷新全部任务详情
  generate_workspace.py <课程目录> <学号> --session <会话文件名>     # 会话工作台

数据源：
  - manifest.json / profile.md / ~/.workbuddy/student-profile.md → 学生与课程信息（身份文件**只取姓名**；学号仅用于与入参比对告警）
  - tasks/learning-tasks.md → 学习任务清单（学习日历：任务ID/任务名/周次/关联备课包）
  - learning-tasks/*.md      → 任务链（方式 1 tasklist，按表头列名映射）
  - sessions/*.md            → 会话记录（方式 2/5 任务链、断点、状态；会话列表索引）
  - learning-log.md          → 任务进度（TASK_DONE_RE）、测验、碎片式、学习日志
  - assessments.md           → 测评台账（达成度 / 讨论 两类证据的权威源；缺失时静默回落到 archives）
  - archives/*.md            → 任务级总结（五要素，挂到任务卡）
  - reports/ 学习材料（*.html，学生根目录）→ 学习成果
  - specs/*.md kb/knowledge-base.md → 知识点掌握度（specs 优先、kb 兜底）
"""
import os, re, json, sys, glob, hashlib
from pathlib import Path
from datetime import datetime

# ── v1.5.46 · F4：学号口径与一致性告警（两脚本逐字一致，勿单侧修改） ──
_SID_NO_RE = re.compile(r"学号\s*\**\s*[：:]\s*([^\s()（）]+)")

def warn_sid_mismatch(arch, sid, where):
    """身份学号 ≠ 课程空间目录名时告警（不阻断）。
    报告/工作台展示的学号一律取目录名（sid）；身份文件的学号只用于本比对。"""
    m = _SID_NO_RE.search(arch or "")
    if not m or m.group(1) == sid:
        return
    print(f"[学号不一致] {where}：学习身份学号（{m.group(1)}）与课程空间目录名（{sid}）不一致"
          f"——报告与教师端「学习报告」表可能出现学号错位，请核对 ~/.workbuddy/student-profile.md",
          file=sys.stderr)
# ── v1.5.46 · F4 块结束 ──

def read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (IOError, OSError):
        return default

# ---------- 关联备课包取值归一化（单一事实源 = course-schema「关联备课包列取值契约」） ----------
# v1.5.43（F14）：本函数在 generate_workspace.py / generate_report.py / sync_console.py 中
# **逐字一致**（由 L1 断言守护），单改一侧即为缺陷。
_SPEC_MARK_RE = re.compile(r"[`‘’“”「」]")
_SPEC_BAKED_RE = re.compile(r"^[（(]|回填")
_SPEC_DASHES = ("-", "—", "－", "–")


def norm_spec_value(v):
    """「关联备课包」单元格取值 → 备课主题名（返回空串 = 未回填）

    契约（course-schema「关联备课包列取值契约」）：写侧一律写**纯文本** `specs/<主题>.md`；
    读侧必须容错两类历史与转换问题——否则知识点恒空、进度 0/0、会话不挂载，且**三重静默无报错**：
      ① 剥 Markdown 行内代码标记与引号——条文示范曾用反引号包裹该值，agent 照抄即中招；
      ② 识别「括号回填示例串」（以括号开头或含「回填」）→ 视为未回填 —— 母版
         `learning-tasks.md.template` 表内示例即此形态，照抄同样静默失效；
      ③ 剥 `specs/` 前缀与 `.md` 后缀（正斜杠 / 反斜杠 / 全角斜杠皆认）；**不按斜杠分段**——
         备课主题本身可能含 `/`（如「循环 for/while」），分段会把主题名截断成「while」。
    """
    if not v:
        return ""
    s = _SPEC_MARK_RE.sub("", v.strip())
    s = re.sub(r"\s+", " ", s).strip()
    if not s or s in _SPEC_DASHES or _SPEC_BAKED_RE.search(s):
        return ""
    s = re.sub(r"^specs\s*[\\/／]\s*", "", s)
    s = re.sub(r"\.md$", "", s, flags=re.I)
    return "" if s in _SPEC_DASHES else s


TASK_DONE_RE = re.compile(r"任务\[([^\]]*)\]\s*(\d+)/(\d+)\s*完成\s*-\s*(.+)")

def kp_match(a, b):
    """知识点模糊匹配（包含或公共词根）"""
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    return any(a[i:i + 2] in b for i in range(len(a) - 1))

UNSAFE_NAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

def safe_name(name):
    """文件名安全化（见 course-schema「文件命名安全化规则」）：
    知识点名/任务名进入文件名前，把 `\\ / : * ? " < > |`、控制字符替换为 `-`，
    去首尾空格与末尾点。只替换非法字符、**不缩略语义**——`/` 会被解析为目录分隔符
    致文件落入子目录，而材料扫描只扫学生根目录顶层 → 材料区一项都没有。
    与 generate_report.py 的报告命名保持同一替换口径。"""
    return UNSAFE_NAME_RE.sub("-", (name or "").strip().rstrip(".")) or "未命名"

DATE_IN_NAME_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")

def date_first_key(path):
    """「取最新」的排序键（v1.5.12）：**文件名日期优先，mtime 仅作同日回退**。

    仅用 mtime 时，复制/解压/从备份恢复会**重置时间戳** → 排序翻转 → 静默取到旧文件
    （实证：任务列表翻转成旧的逐知识点列表，与备课包声明的学习组织方式不符；
     会话文件翻转会让 self/review 报告取错知识点）。
    正常目录里文件名日期与 mtime 同序，故本改动**只在 mtime 失真时生效**。"""
    m = DATE_IN_NAME_RE.search(os.path.basename(path))
    return (m.group(1) if m else "", os.path.getmtime(path))

def pref_row(section, label):
    """本课程偏好表按「行标签 + 反引号存储值」取值（v1.5.32）。

    **列序无关**（现行表：`| 字段 | 中文名 | 存储值 | 配置时间 |`）——旧式写法**跨行贪婪**：
    首个「学习路线」命中表格行（该行无冒号），便一路吃到下文「偏好生效说明」正文的冒号，
    于是取到「仅**方式」这类正文片段（v1.5.32 修，旧写法见备份包）。
    返回 (存储值 ID, 中文名)；未命中返回 (None, None)。
    与 generate_report.py 的同名函数同一口径（两脚本成对，勿单改一处）。"""
    m = re.search(rf"^\|\s*{re.escape(label)}\s*\|(.*)$", section, re.M)
    if not m:
        return None, None
    row = m.group(1)
    cells = [c.strip() for c in row.split("|")]
    mid = re.search(r"`([^`]+)`", row)
    name = re.split(r"[（(]", cells[0], maxsplit=1)[0].strip() if cells and cells[0] else ""
    return (mid.group(1) if mid else None), (name or None)

def pref_table_present(section):
    """偏好表存在性——表头行 `| 字段 |`（v1.5.37）。"""
    return bool(re.search(r"^\|\s*字段\s*\|", section, re.M))


def warn_pref_missing(section, where=""):
    """`profile.md` 存在但偏好表**零命中** → 写 stderr 告警（v1.5.37）。

    静默回退硬编码默认值是缺陷：学生实际选择的路线/风格被无声覆盖，
    工作台与报告都显示默认值且不报错。落盘格式必须按 course-import Step 4 的
    「profile.md 落盘模板」（表头 `| 字段 | 中文名 | 存储值 | 配置时间 |` + 反引号英文 ID）。
    与 generate_report.py / generate_workspace.py 的同名函数同一口径（两脚本成对，勿单改一处）。"""
    if section.strip() and not pref_table_present(section):
        sys.stderr.write(
            "[warn] 「本课程偏好表」零命中（未识别到 `| 字段 | 中文名 | 存储值 | 配置时间 |` 表行）"
            + (f"：{where}" if where else "")
            + "；偏好取值已回退默认值，学生实际选择可能被无声覆盖。"
              "请按 course-import Step 4「profile.md 落盘模板」重写该文件。\n")


def effective_kps(t):
    """归属匹配用的知识点键（见 course-schema「待备课任务的归属兜底」）：
    任务知识点为空（待备课——「关联备课包」未回填）时退回**任务名**兜底，
    使该任务的学习材料/会话/碎片式学习仍能归入其任务页。仅用于归属匹配，
    **不参与进度计算**（待备课任务进度仍为 0/待备课，不虚增知识点）。"""
    kps = [k for k in (t.get("kps") or []) if k]
    if kps:
        return kps
    return [t["name"]] if t.get("name") else []

KP_SEP_RE = re.compile(r"\s*[/、;；]\s*")

def split_kps(kp_v):
    """「知识点」列 → 知识点列表（v1.5.9：整体学习阶段1 任务写多知识点、用 / 分隔，
    见 course-schema「阶段1 任务列表的「知识点」列约定」）。
    「覆盖全部知识点」是阶段2 单元级任务专属信号，不拆分。"""
    v = (kp_v or "").strip()
    if not v:
        return []
    if v == "覆盖全部知识点":
        return [v]
    parts = [p for p in KP_SEP_RE.split(v) if p]
    return parts or [v]

def is_unit_stage1_task(name):
    """整体学习阶段1 任务（整体讲解 + 整体目标测评，覆盖本学习单元全部知识点 · v1.5.9）"""
    n = name or ""
    return "整体" in n and ("讲解" in n or "目标测评" in n)

# ══════════════════════════════════════════════════════════════
# 学习组织方式（2026-10-29 口径变更 · 学习粒度统一为整体学习）
# ══════════════════════════════════════════════════════════════
# 备课包**不再声明**学习粒度，学生端**不再读取**该声明（原 `parse_granularity()` 已删除，
# 原「声明 ↔ 形态」一致性告警亦已取消——无声明可比对）。
#
# **唯一保留的能力 = 任务形态识别**（`is_unit_stage1_task` / `split_kps`）：
# 存量学生任务表可能仍是 v1.5.9–v1.5.49 期间生成的**逐知识点形态**，必须照旧按形态渲染
# （进度分母、掌握度归因、材料归并都依赖它）。形态识别**不读声明、不改判定**。
#
# 存量备课包若仍带 `> **学习粒度**：… ｜ **整体学习目标**：…` 行 → **静默忽略**
# （不解析、不报错、不告警）。


def warn_misplaced_html(sdir):
    """预警：学习材料 HTML 落入学生目录子文件夹（多因知识点名含 `/` 未安全化）。
    材料扫描只扫顶层 → 此类文件不会被列出（材料区「一项都没有」）。返回命中的路径。"""
    hits = []
    if not os.path.isdir(sdir):
        return hits
    for sub in sorted(os.listdir(sdir)):
        subp = os.path.join(sdir, sub)
        if not os.path.isdir(subp):
            continue
        for r, _, fs in os.walk(subp):
            for f in fs:
                # v1.5.21：补 `-讲义-`（v1.5.12 载体落盘改名后此处漏同步 → 讲义材料误落子目录不告警）
                if f.endswith(".html") and ("-动画-" in f or "-讲义-" in f or "-讲解-" in f):
                    hits.append(os.path.join(r, f))
    for h in hits:
        print(f"⚠️ 学习材料 HTML 落入子目录，材料区不会列出：{h}")
        print("   → 知识点/任务名含非法字符（如 `/`）？请按「文件命名安全化规则」改名后平铺到学生根目录")
    return hits

# ---------- 任务链 ----------

def parse_tasklist(file):
    """learning-tasks/<备课主题>-<日期>.md 任务表 → [{name, type, kp}]（按表头列名映射）"""
    tasks = []
    lines = read(file).splitlines()
    header_idx = name_i = type_i = kp_i = None
    for i, line in enumerate(lines):
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if any("任务名称" in c for c in cells) and any("知识点" in c for c in cells):
            header_idx = i
            for j, c in enumerate(cells):
                if "任务名称" in c:
                    name_i = j
                elif "活动" in c:
                    type_i = j
                elif "知识点" in c:
                    kp_i = j
            break
    if header_idx is None:
        return tasks
    for line in lines[header_idx + 1:]:
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells and cells[0].isdigit():
            tasks.append({
                "name": cells[name_i] if name_i is not None and name_i < len(cells) else "",
                "type": cells[type_i] if type_i is not None and type_i < len(cells) else "",
                "kp": cells[kp_i] if kp_i is not None and kp_i < len(cells) else "",
            })
    return tasks

# ---------- 会话 ----------

SESSION_FILE_RE = re.compile(r"^(lesson|self|review)-(.+?)-(\d{4}-\d{2}-\d{2})\.md$")

def parse_session_meta(fname):
    """会话文件名 → {type, topic, date}（lesson/self/review）或 None"""
    m = SESSION_FILE_RE.match(fname)
    if not m:
        return None
    return {"type": m.group(1), "topic": m.group(2), "date": m.group(3)}

def parse_session_chain(file):
    """sessions/*.md → {tasks:[{name}], cur, total, status}（方式 2/5 任务链来源）"""
    content = read(file)
    result = {"tasks": [], "cur": 1, "total": 0, "status": ""}
    m = re.search(r"任务链[^：:]*[：:]\s*\[([^\]]*)\]", content)
    if m:
        result["tasks"] = [{"name": x.strip()} for x in m.group(1).split("→") if x.strip()]
    m = re.search(r"当前任务[^：:]*[：:]\s*\[(\d+)/(\d+)\]", content)
    if m:
        result["cur"] = int(m.group(1))
        result["total"] = int(m.group(2))
    m = re.search(r"状态[^：:]*[：:]\s*(\S+)", content)
    if m:
        result["status"] = m.group(1).strip()
    return result

# ---------- 知识点与难度（specs 优先、kb 兜底） ----------

# ── 备课包范围表「节起始」判据（v1.5.40 加固；与 generate_report.py 逐字一致，两脚本成对，勿单改一处）──
# 动因（真实演练实测 F1）：原判据为「行内含该模块名」——**正文任何位置提及都算节起始**。备课包母版
# （course-init/templates/lesson-spec.md.template）第 7 行的说明段为讲清「不得出现另一个禁词」的约束，
# 写到了本模块名 → 说明段先命中节起始，真模块标题随即被 `s.startswith("## ")` 判成**终止符**
# → 知识点列表恒为空（报告报「未找到学习范围」、工作台知识点数为 0，两者都不指向真实原因）。
# 加固：节起始必须是**标题行**（`##`~`####`）且含模块名；正文提及一律不生效。
# **失效回落**：整份 spec 找不到标题形态的模块头时（教师写成非标准标题），回落旧判据并告警——
# 宁可保留「旧行为可用」，也不要让加固把本来能解析的备课包变成解析不了（fail-open，不静默）。
SCOPE_HEADING_RE = re.compile(r"^#{2,4}\s+.*学习范围与目标")

def scope_start_gate(spec):
    """→ (判定函数, 是否回落旧判据)。与 generate_report.py 逐字一致，勿单改一处。"""
    if any(SCOPE_HEADING_RE.match(l.strip()) for l in spec.splitlines()):
        return (lambda line: bool(SCOPE_HEADING_RE.match((line or "").strip()))), False
    return (lambda line: "学习范围与目标" in (line or "")), True

def parse_spec_kps(course_dir, topic):
    """备课包 specs/<topic>.md「学习范围与目标」表 → [知识点]（按列名映射）

    v1.5.43（F14）：入口统一走 norm_spec_value——4 个调用点（parse_learning_tasks /
    parse_spec_kp_meta / collect_kps / build_session_data）传入污染取值时不再静默取空。"""
    topic = norm_spec_value(topic)
    if not topic:
        return []
    spec = read(os.path.join(course_dir, "specs", f"{topic}.md"), "")
    if not spec:
        return []
    kps = []
    in_scope = False
    kp_i = None
    gate, fell_back = scope_start_gate(spec)
    if fell_back:
        print(f"[warn] 备课包 specs/{topic}.md 的模块头未写成标题行（## ~ ####），已回落旧判据："
              f"正文提及该模块名会劫持节起始，建议改写为标准标题。", file=sys.stderr)
    for line in spec.splitlines():
        s = line.strip()
        # v1.5.24（J2）：节终止判据 = `---` **或下一个二级标题**——只认 `---` 时，教师漏写分隔线会让
        # 解析一路吃到「权威学习材料与融入规则」表（其「关联知识点」列与「类型」列同名不同义），
        # 表现为知识点重复 + 类型取到材料类型（text/image）→ 掌握门静默错判、且不报错
        if in_scope and (s.startswith("---") or s.startswith("## ")):
            break
        if gate(line):                       # v1.5.40：节起始必须是标题行（正文提及不再劫持）
            in_scope = True
            continue
        if not (in_scope and line.startswith("|")):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if any("知识点" in c for c in cells) and any(c in ("序号", "#", "编号", "No.", "No") for c in cells):
            # v1.5.20：取**首个**含「知识点」的列——与 parse_spec_kp_meta 同规则（多列时防键错位）
            kp_i = next((j for j, c in enumerate(cells) if "知识点" in c), None)
            continue
        if kp_i is not None and cells and cells[0].isdigit():
            if kp_i < len(cells) and cells[kp_i].strip():
                kps.append(cells[kp_i].strip())
    return kps

def _kb_split_cells(line):
    """表格行 → 单元格列表（知识库解析专用；与 learning-calendar.py / generate_report.py 逐字一致）。"""
    return [c.strip() for c in line.strip("|").split("|")]

def _kb_is_sep_row(cells):
    """Markdown 表分隔行判据：全部单元格为 `---` / `:--:` 形态。"""
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells)

def _kb_is_header_row(cells, nxt_line):
    """知识库表头判据（单一事实源 = course-schema「知识库列契约」）。

    必须同时满足：① 本行含「知识点」列名 ② 紧随下一行为分隔行。
    不得只判 `any("知识点" in c)`——「一句话说明」列含「知识点/难度」字样时，数据行会被
    误判为表头并整行跳过 → 知识点静默丢失（工作台知识点数变 0/N，不报错）。
    """
    if not any("知识点" in c for c in cells):
        return False
    return nxt_line is not None and _kb_is_sep_row(_kb_split_cells(nxt_line))

def parse_kb(course_dir):
    """知识库表 → [(知识点, 难度)]（按列名映射；兼容 5 列旧表与 6 列新表）"""
    kps = []
    kb = read(os.path.join(course_dir, "kb", "knowledge-base.md"), "")
    kp_i = diff_i = None
    lines = kb.splitlines()
    for idx, line in enumerate(lines):
        if not line.startswith("|"):
            continue
        cells = _kb_split_cells(line)
        if _kb_is_header_row(cells, lines[idx + 1] if idx + 1 < len(lines) else None):
            kp_i = next(j for j, c in enumerate(cells) if "知识点" in c)
            diff_i = next((j for j, c in enumerate(cells) if "难度" in c), None)
            continue
        if kp_i is not None and diff_i is not None and len(cells) > max(kp_i, diff_i):
            kp, diff = cells[kp_i], cells[diff_i]
            if kp and diff in ("初级", "中级", "高级"):
                kps.append((kp, diff))
    return kps

def collect_kps(course_dir, topics):
    """知识点列表（specs 优先、kb 兜底）"""
    kps = []
    seen = set()
    for topic in topics:
        for kp in parse_spec_kps(course_dir, topic):
            if kp not in seen:
                seen.add(kp)
                kps.append(kp)
    for kp, _ in parse_kb(course_dir):
        if kp not in seen:
            seen.add(kp)
            kps.append(kp)
    return kps

# ---------- 测验 / 掌握度 ----------

# ---------- 知识点类型与掌握判定（v1.5.18 · 单一事实源 = course-schema） ----------

KP_TYPES = ("记忆", "步骤", "概念", "设计")
QUANT_TYPES = ("记忆", "步骤")          # 定量门（测验证据）
GATE_THRESHOLD = 60                     # 定量门阈值（%）
RECENCY_WEIGHTS = (0.5, 0.7, 0.85, 0.95, 1.0)   # 旧 → 新
MIN_EVIDENCE_FULL = 3                   # 「已掌握」所需最少证据条数

_TYPE_CUES = (   # 动词线索，按「最需理解」降序（设计 > 概念 > 步骤 > 记忆）
    ("设计", ("设计", "论证", "评价", "规划", "迁移")),
    ("概念", ("阐述", "说明", "描述", "区分", "概括", "举例", "解释", "辨析")),
    ("步骤", ("步骤", "推导", "计算", "实现", "编写", "调试", "运行", "运用", "声明")),
    ("记忆", ("列举", "说出", "复述", "识别", "记住")),
)
_EVAL_WORDS = "全部达成|部分达成|未达成|全部理解|部分理解|需要重新讲解"
# v1.5.20：单元级活动档案排除词表——与 generate_report.py 的 _UNIT_WORDS **逐字一致**（勿单改一侧）
UNIT_ARCHIVE_WORDS = ("问题讨论", "讨论", "费曼", "复述", "测验", "单元", "评价")

def parse_spec_kp_meta(course_dir, topic):
    """specs「学习范围与目标」表 → {知识点: {"type", "objective"}}（按列名映射；无「类型」列时 type 为空）"""
    topic = norm_spec_value(topic)          # v1.5.43（F14）：入口统一归一化
    if not topic:
        return {}
    spec = read(os.path.join(course_dir, "specs", f"{topic}.md"), "")
    if not spec:
        return {}
    meta, kp_i, obj_i, ty_i = {}, None, None, None
    in_scope = False
    gate, _ = scope_start_gate(spec)     # v1.5.40：告警由 parse_spec_kps 统一发出（同一份 spec 不重复告警）
    for line in spec.splitlines():
        s = line.strip()
        # v1.5.24（J2）：节终止 = `---` 或下一个二级标题（与 parse_spec_kps 逐字一致，两脚本成对维护）
        if in_scope and (s.startswith("---") or s.startswith("## ")):
            break
        if gate(line):                       # v1.5.40：节起始必须是标题行（正文提及不再劫持）
            in_scope = True
            continue
        if not (in_scope and line.startswith("|")):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if any("知识点" in c for c in cells) and any(c in ("序号", "#", "编号", "No.", "No") for c in cells):
            kp_i = next((j for j, c in enumerate(cells) if "知识点" in c), None)
            obj_i = next((j for j, c in enumerate(cells) if "教学目标" in c), None)
            ty_i = next((j for j, c in enumerate(cells) if c == "类型"), None)
            continue
        if kp_i is not None and cells and cells[0].isdigit() and kp_i < len(cells) and cells[kp_i].strip():
            meta[cells[kp_i].strip()] = {
                "type": cells[ty_i].strip() if (ty_i is not None and ty_i < len(cells)) else "",
                "objective": cells[obj_i].strip() if (obj_i is not None and obj_i < len(cells)) else "",
            }
    return meta

def infer_kp_type(objective):
    """按「教学目标」行为动词推断类型；判不出（含纯状态词）→ 回退「概念」（定性门）"""
    txt = objective or ""
    for ty, cues in _TYPE_CUES:
        if any(c in txt for c in cues):
            return ty
    return "概念"

def kp_type_of(kp, spec_meta):
    m = (spec_meta or {}).get(kp) or {}
    t = (m.get("type") or "").strip()
    return t if t in KP_TYPES else infer_kp_type(m.get("objective", ""))

def gate_of(kp_type):
    """记忆 / 步骤 → 定量门；概念 / 设计 → 定性门"""
    return "定量" if kp_type in QUANT_TYPES else "定性"

def parse_feynman_results(log_md):
    """费曼复述结果行 → {知识点: [结果,…]}（无「结果:」字段的历史行视为未判定，不收）

    v1.5.21：**碎片式行（[专项]/[答疑]/[载体自查]/[待复核]）一律不收**——方式 3/4 的碎片式费曼
    按 course-schema「不计入掌握度、不占进度」处理。此前只有测验行有碎片防御（v1.5.20），
    费曼行漏同步 → `[专项] 费曼复述 X 结果:深刻理解` 会被判为定性门证据直接「已掌握」。"""
    out = {}
    for line in (log_md or "").splitlines():
        if "费曼复述" not in line:
            continue
        if is_fragment_line(line):      # v1.5.21：与测验行同判据（碎片式不计掌握度）
            continue
        m = re.search(r"结果[:：]\s*(深刻理解|基本正确|尚需巩固)", line)
        if not m:
            continue
        kp = re.search(r"费曼复述\s+(.+?)(?:\s*\[|\s+结果[:：]|\s+缺口[:：]|$)", line)
        name = kp.group(1).strip() if kp else ""
        if name:
            out.setdefault(name, []).append(m.group(1))
    return out

def weighted_rate(hits):
    """最近 ≤5 条证据的**归一化递增加权正确率**（%）；无证据 → None

    权重按**证据时间序（旧→新）**取 `RECENCY_WEIGHTS` 的前 len 项——证据越多，新证据的相对权重越大
    （2 条时 0.5:0.7；5 条时 0.5:1.0），即「最近表现主导、历史证据只作背景」。"""
    if not hits:
        return None
    recent = hits[-5:]
    ws = RECENCY_WEIGHTS[:len(recent)]
    return sum(w * r for w, r in zip(ws, recent)) / sum(ws)

def kp_hits(kp, quizzes, topics_map):
    """该知识点的测验证据（正确率 int 列表，按时间序）

    v1.5.20：**范围命中口径与报告 `range_hits_kp` 完全一致**——范围名恰为**已知学习单元名**时
    **只按映射判定**（不再做子串匹配），否则按「互为子串」判定。历史上此处子串优先、报告映射优先，
    当单元名恰为**跨单元知识点名**的超串时工作台会误命中（同一知识点两侧证据集不同）。"""
    out = []
    for q in quizzes:
        if q["rate"] == "—":
            continue
        rng = q.get("range") or ""
        if not rng:
            continue
        if topics_map and rng in topics_map:
            hit = kp in topics_map[rng]
        else:
            hit = (rng in kp or kp in rng)
        if hit:
            out.append(int(q["rate"].rstrip("%")))
    return out

def kp_arch_eval(sdir, kp):
    """目标测评达成度（定性门证据）：取该知识点**最新一条相关档案**，**明细优先、命不中回退统一值**

    v1.5.20：与 `generate_report.py` 的 `kp_archives + arch_eval` **同语义**——相关档案选取词表
    （`UNIT_ARCHIVE_WORDS`）、优先级（完整去空格子串 > 词根兜底）、回退行为（无明细时取统一值）
    **逐项一致**。历史上此处「只有统一值时不归因」而报告「回退统一值」，导致同一知识点两侧判定相反。
    档案选取口径见 course-schema「目标测评明细 · 档案选取与取值口径」。"""
    if not sdir or not kp:
        return ""
    rows = parse_task_summaries(sdir)
    ks = re.sub(r"\s+", "", kp)

    def _txt(x):
        return ((x.get("task") or "") + " " + (x.get("fname") or "")).strip()

    def _ns(s_):
        return re.sub(r"\s+", "", s_)

    def _is_unit_arch(x):
        t = _ns(_txt(x))
        return any(w in t for w in UNIT_ARCHIVE_WORDS)

    cands = [x for x in rows if not _is_unit_arch(x) and ks and ks in _ns(_txt(x))]
    if not cands:
        cands = [x for x in rows if not _is_unit_arch(x) and kp_match(kp, _txt(x))]
    row = max(cands, key=lambda x: x.get("date") or "") if cands else None
    if not row:
        return ""
    txt = row.get("mastery") or ""
    km = re.search(rf"{re.escape(kp)}[^\u4e00-\u9fff]{{0,12}}?({_EVAL_WORDS})", txt)
    if km:
        return km.group(1)
    m = re.search(rf"目标测评[^\u4e00-\u9fff]{{0,8}}?({_EVAL_WORDS})", txt)
    return m.group(1) if m else ""

def feyn_hits(kp, feyn):
    """知识点 → 费曼结果列表（精确键优先，其次模糊匹配）

    v1.5.21：费曼行的知识点名经**文件名安全化**后（如 `循环 for/while` → `循环 for-while`）与
    specs 中的原知识点名**逐字不同** → 精确取键取不到 → 定性证据**静默丢失**（概念/设计型
    知识点明明做了费曼却判「学习中」）。现先精确取、命不中再按去空格子串 + 词根兜底；
    与 generate_report.py 的 `feyn_hits` 成对同义。"""
    if not feyn:
        return []
    if kp in feyn:
        return list(feyn[kp])
    ks = re.sub(r"\s+", "", kp or "")
    out = []
    for k, v in feyn.items():
        kks = re.sub(r"\s+", "", k or "")
        if kp_match(kp, k) or (ks and kks and (ks in kks or kks in ks)):
            out.extend(v)
    return out

def kp_mastery(kp, quizzes, topics_map, spec_meta=None, feyn=None, sdir=None):
    """知识点掌握状态（口径见 course-schema「知识点类型与掌握判定」）
    → {"status", "rate", "type", "gate", "n", "w", "note"}"""
    ty = kp_type_of(kp, spec_meta)
    gate = gate_of(ty)
    base = {"type": ty, "gate": gate, "n": 0, "w": None, "rate": "—", "note": ""}
    if gate == "定性":
        led = ledger_load(sdir)
        arch = led["eval"].get(kp) or kp_arch_eval(sdir, kp)   # v1.5.43：台账优先、无台账回落档案
        res = feyn_hits(kp, feyn)
        dres = led["disc"].get(kp, "")                          # 问题讨论三维评价（定性门证据之一）
        if any(r in ("深刻理解", "基本正确") for r in res):
            return dict(base, status="已掌握", rate="定性通过", n=1, note="费曼复述通过（解释性证据）")
        if arch in LEDGER_EVAL_PASS:
            return dict(base, status="已掌握", rate="定性通过", n=1, note="目标测评全部达成")
        if dres in LEDGER_DISC_PASS:
            return dict(base, status="已掌握", rate="定性通过", n=1, note="问题讨论达标（三维评价证据）")
        if res or arch or dres:
            # v1.5.43：失败原因**按实际未通过的证据逐项列出**——原实现一律写「需用自己的话讲清
            # （费曼复述）」，当未通过的是目标测评或问题讨论时提示词会指向错误方向。
            _fails = []
            if res:
                _fails.append("费曼复述未通过")
            if arch:
                _fails.append(f"目标测评{arch}")
            if dres:
                _fails.append(f"问题讨论{dres}")
            return dict(base, status="学习中", rate="定性未通过", n=0,
                        note="定性证据未通过（" + "；".join(_fails)
                             + "）——建议用自己的话讲清并复核讨论薄弱环节")
        # v1.5.18：无定性证据 → **回退定量门**（不因未做费曼而否掉已达成的测验进度）
        hits = kp_hits(kp, quizzes, topics_map)
        if hits:
            w, n = weighted_rate(hits), len(hits)
            rate = f"{round(w)}%"
            status = ("已掌握" if (w >= GATE_THRESHOLD and n >= MIN_EVIDENCE_FULL)
                      else ("初步达成" if w >= GATE_THRESHOLD else "学习中"))
            return dict(base, status=status, rate=rate, n=n, w=w,
                        note=f"定量回退（{n} 次证据 · 加权 {round(w)}%）——建议用费曼复述复核")
        return dict(base, status="未开始")
    hits = kp_hits(kp, quizzes, topics_map)
    if not hits:
        return dict(base, status="未开始")
    w, n = weighted_rate(hits), len(hits)
    rate = f"{round(w)}%"
    if w >= GATE_THRESHOLD:
        if n >= MIN_EVIDENCE_FULL:
            return dict(base, status="已掌握", rate=rate, n=n, w=w, note=f"加权 {round(w)}%（{n} 次证据）")
        return dict(base, status="初步达成", rate=rate, n=n, w=w,
                    note=f"加权 {round(w)}%（仅 {n} 次证据，建议再测 {MIN_EVIDENCE_FULL - n} 次）")
    return dict(base, status="学习中", rate=rate, n=n, w=w, note=f"加权 {round(w)}%（未达 {GATE_THRESHOLD}%）")

def pending_consolidation(kps, quizzes, topics_map, spec_meta=None, feyn=None, sdir=None):
    """待巩固清单（**派生重算**）：当前加权 <60% 或证据不足的知识点；后续证据达标即自动移出"""
    out = []
    for kp in kps:
        info = kp_mastery(kp, quizzes, topics_map, spec_meta, feyn, sdir)
        if info["status"] in ("学习中", "初步达成"):
            out.append({"name": kp, "status": info["status"], "type": info["type"],
                        "gate": info["gate"], "rate": info["rate"], "note": info["note"]})
    return out

def kb_fingerprint(course_dir):
    """课程知识库指纹：kb/ 下全部文件按相对路径升序 `路径:内容sha256` 拼接后再 sha256，取前 12 位"""
    kb = os.path.join(course_dir, "kb")
    items = []
    for dp, _dn, fns in os.walk(kb):
        for f in fns:
            p = os.path.join(dp, f)
            try:
                h = hashlib.sha256(open(p, "rb").read()).hexdigest()
            except OSError:
                continue
            items.append(f"{os.path.relpath(p, kb)}:{h}")
    if not items:
        return ""
    return "sha256:" + hashlib.sha256("|".join(sorted(items)).encode("utf-8")).hexdigest()[:12]

def stale_materials(sdir, kb_fp):
    """学生根目录材料 HTML 中**知识库指纹不一致**的文件名列表（v1.5.20 · 与 generate_report.py 同名同义）

    与 `list_contents` 的取件范围一致（排除工作台页面），但**不做 8 条展示截断**——供 `stale_count`
    与新增的汇总提示使用（否则第 9 条及以后的过期材料不会被提示）。"""
    out = []
    if not kb_fp or not os.path.isdir(sdir):
        return out
    for f in sorted(os.listdir(sdir)):
        if not f.endswith(".html") or f == "learning-workspace.html":
            continue
        if re.match(r"LT\d+\.html$", f) or re.match(r"(lesson|self|review)-.+\.html$", f):
            continue
        if carrier_freshness(f, sdir, kb_fp) == "stale":
            out.append(f)
    return out


def carrier_freshness(fname, sdir, kb_fp):
    """材料新鲜度："fresh"（指纹一致）｜"stale"（知识库已更新，可能过期）｜"unknown"（未登记指纹）"""
    if not fname.endswith(".html") or not kb_fp:
        return "unknown"
    try:
        head = read(os.path.join(sdir, fname))[:4000]
    except OSError:
        return "unknown"
    m = re.search(r'<meta\s+name="kb-fingerprint"\s+content="([^"]+)"', head)
    if not m:
        return "unknown"
    return "fresh" if m.group(1).strip() == kb_fp else "stale"


def refresh_fresh(entry, scan, sdir, kb_fp):
    """材料条的 `fresh` 按**目录现状**重算——**顶层与 `group` 成员一律重算**（v1.5.40）。

    动因（真实演练实测 F6）：任务页材料来源 = 会话快照 ∪ 目录扫描，原实现只刷顶层 `fresh`，
    而 `merge_unit_contents` 摊平时**只取 `group` 成员**（顶层被丢弃）→ 刷新值被重新捞回，
    任务页材料恒显示「未登记新鲜度」。会话快照记的是**生成时**状态，本就不该直接呈现；
    另有姊妹缺陷：会话快照构造处 `list_contents` 漏传 kb_fp → 快照内一律 unknown。
    两处都修后，**历史快照无需迁移**——渲染时即被重算为现值。"""
    e = dict(entry)
    live = scan.get(e.get("rel"))
    e["fresh"] = live["fresh"] if live else carrier_freshness(e.get("fname", ""), sdir, kb_fp)
    if e.get("group"):
        e["group"] = [refresh_fresh(m, scan, sdir, kb_fp) for m in e["group"]]
    return e

# v1.5.20：行首标记识别（碎片式行 / 会话类型行的**统一判据**，两脚本逐字一致、勿单改一侧）
# 动因：原报告侧用 `line.startswith("[待复核]")` 判定前缀，而日志行实际写作「时间戳在前」
# （`[2026-09-26 20:12] [待复核] …`）→ 前缀排除**静默失效**（该行混入报告统计）；
# 工作台侧则用宽松的 `in` 判定。现统一为「取行首方括号标记序列、与标记表求交」，
# 时间戳与标记的先后顺序均不受影响。
# v1.5.21：**先剥离行首的列表符与「裸时间戳」**再取标记序列——course-schema 的硬格式是
# `[YYYY-MM-DD HH:MM] [标记]`，但历史/手写日志存在两种写法：`2026-09-26 20:12 [专项] …`
# （时间戳无方括号）与 `- [专项] …`（Markdown 列表符）。二者都会让 v1.5.20 的判据整条失效
# → 碎片式行重新混入统计与掌握度。剥离**仅限行首**，正文中的方括号不受影响。
# 与 generate_report.py 逐字一致（两脚本成对，勿单改一处）。
_LINE_PREFIX_STRIP_RE = re.compile(
    r"^\s*(?:[-*\u00b7\u2022]\s+)?(?:\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?\s*)?")
_LINE_MARKS_RE = re.compile(r"^((?:\[[^\]]*\]\s*)+)")
SESSION_MARKS = ("self", "review")
FRAGMENT_MARKS = ("专项", "答疑", "载体自查", "待复核")


def line_marks(text):
    """行首方括号标记序列 → 标记集合（含时间戳标记，调用方按需过滤）"""
    s = _LINE_PREFIX_STRIP_RE.sub("", text or "")      # v1.5.21：剥离列表符与裸时间戳
    m = _LINE_MARKS_RE.match(s)
    return set(re.findall(r"\[([^\]]*)\]", m.group(1))) if m else set()


def strip_marks(text):
    """剥去行首的列表符 / 裸时间戳 / 方括号标记序列 → 正文（与 `line_marks` 同一剥离口径）"""
    s = _LINE_PREFIX_STRIP_RE.sub("", text or "")
    return _LINE_MARKS_RE.sub("", s).strip()


def is_fragment_line(text):
    """碎片式行（方式 3/4 与审校上报）：[专项]/[答疑]/[载体自查]/[待复核] —— 不参与统计"""
    return bool(line_marks(text) & set(FRAGMENT_MARKS))


def is_session_mark_line(text):
    """带会话类型标记的行：[self]/[review]"""
    return bool(line_marks(text) & set(SESSION_MARKS))


def parse_quizzes(log_md):
    """learning-log 测验行 → [{time, range, rate, err_type, seq}]

    v1.5.19：**「测验修正」行覆盖同序号测验行的正确率**——单题作废（答案有误 / 出处不明 / 解析矛盾）
    后的唯一合规修正路径；原测验行**保留不改**（历史不可改），修正值参与掌握度计算。"""
    quizzes, fixes = [], {}
    for line in log_md.splitlines():
        if "测验修正" in line:
            m_n = re.search(r"测验修正\s*测验?\s*(\d+)", line)
            m_r = re.search(r"正确率[:：]\s*(\d+)%", line)
            if m_n and m_r:
                fixes[m_n.group(1)] = m_r.group(1) + "%"
            continue
        if not ("正确率" in line or re.search(r"测验\s*\d+\s*范围", line)):
            continue
        if is_fragment_line(line):      # v1.5.20：统一判据（原为 in 判定，与报告侧不一致）
            continue
        tm = re.search(r"\[(\d{4}-\d{2}-\d{2}[^\]]*)\]", line)
        m_rng = re.search(r"范围[:：]\s*(.+?)(?:\s+正确率|$)", line)
        m_rate = re.search(r"(\d+)%", line)
        m_err = re.search(r"错误类型[:：](\S+)", line)
        m_n = re.search(r"测验\s*(\d+)", line)
        quizzes.append({
            "time": tm.group(1).strip() if tm else "—",
            "range": m_rng.group(1).strip() if m_rng else "",
            "rate": m_rate.group(1) + "%" if m_rate else "—",
            "err_type": m_err.group(1).strip() if m_err else "",
            "seq": m_n.group(1) if m_n else "",
        })
    for q in quizzes:          # 应用修正（覆盖同序号正确率）
        if q.get("seq") and q["seq"] in fixes:
            q["rate"] = fixes[q["seq"]]
    return quizzes

def grade_of(rate):
    num = int(rate.rstrip("%"))
    return "优秀" if num >= 80 else ("良好" if num >= 60 else ("需巩固" if num >= 40 else "未掌握"))

def compute_mastery(kps, quizzes, topics_map, spec_meta=None, feyn=None, sdir=None):
    """知识点掌握度矩阵（v1.5.18）：类型 / 门 / 加权正确率 / 掌握状态 / 评级
    rate：定量门为归一化递增加权正确率；定性门为「定性通过 / 定性未通过」；无证据为「—」"""
    mastery = []
    for kp in kps:
        info = kp_mastery(kp, quizzes, topics_map, spec_meta, feyn, sdir)
        rate = info["rate"]
        if rate.endswith("%"):
            grade = grade_of(rate)
        elif rate == "—":
            grade = "尚未测验"
        else:
            grade = rate
        mastery.append({"name": kp, "rate": rate, "grade": grade, "type": info["type"],
                        "gate": info["gate"], "status": info["status"], "n": info["n"],
                        "note": info["note"]})
    return mastery

# ---------- 任务级总结（archives） ----------

# ---------- 测评台账（assessments.md）：知识点级证据的权威源 ----------
# v1.5.43（F14/F16）：单一事实源 = course-schema「测评台账」。写侧按活动收尾**逐行追加**；
# 读侧（学习工作台 + 报告）**共读本解析**——本块在两个脚本中**逐字一致**（L1 断言守护，单改一侧即缺陷）。
# 为什么要有它（三条已实测的结构性缺陷，非「再加一层」）：
#   ① 目标达成度原先埋在 archives「掌握情况」的**散文**里，整体学习下多知识点**共用一句话**
#      → 消费端只能用脆弱正则抠明细，报告「针对性建议」曾因此把已全部达成的知识点误判为未达成；
#   ② 讨论三维评价原先只写 learning-log，而**没有任何消费者**（两脚本零命中），且实测多为
#      「讨论:列表与元组对比 …」**不含知识点名** → 无法可靠归因，故改为按知识点落台账；
#   ③ 「同一口径两处实现」靠注释约束（工作台 ↔ 报告），台账把证据收敛成**结构化直读**。
LEDGER_FILE = "assessments.md"
LEDGER_EVAL_KIND = "达成度"
LEDGER_DISC_KIND = "讨论"
LEDGER_EVAL_PASS = ("全部达成", "全部理解")
LEDGER_EVAL_FAIL = ("部分达成", "未达成", "部分理解", "需要重新讲解")
LEDGER_DISC_PASS = ("达标",)
_LEDGER_CACHE = {}


def parse_assessment_ledger(sdir):
    """students/<学号>/assessments.md → [{date, session, activity, kp, kind, result, detail, note}]

    只收「表头同时含『知识点』与『证据类型』」的契约表行——文件允许附补充表，沿用上一张表的
    列索引会把补充表行当证据行（与 tasks 清单「只收表头契约表」同一手法）。
    文件不存在 → []（未启用台账的存量课程，读侧**静默回落**既有解析）。
    """
    content = read(os.path.join(sdir or "", LEDGER_FILE))
    if not content:
        return []
    rows, in_tbl = [], False
    for line in content.splitlines():
        if not line.strip().startswith("|"):
            in_tbl = False
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if any("知识点" in c for c in cells) and any("证据类型" in c for c in cells):
            in_tbl = True
            continue
        if not in_tbl or not cells or len(cells) < 6:
            continue
        if set("".join(cells)) <= set(":- "):      # 分隔行
            continue
        rows.append({"date": cells[0], "session": cells[1], "activity": cells[2],
                     "kp": cells[3], "kind": cells[4], "result": cells[5],
                     "detail": cells[6] if len(cells) > 6 else "",
                     "note": cells[7] if len(cells) > 7 else ""})
    return rows


def ledger_maps(rows):
    """台账行 → {"eval": {知识点: 最新达成度}, "disc": {知识点: 最新讨论结果}, "n": 行数}

    取**最新一条**（按日期升序、同日按文件顺序后者覆盖）——与「档案取最新」同口径。
    达成度与讨论均为概念/设计型**定性门证据**（达成度仅「全部达成」判通过）；达成度**不参与定量门**。
    """
    ev, dc = {}, {}
    for r in sorted(rows, key=lambda x: x.get("date") or ""):
        kp, kind, res = (r.get("kp") or ""), (r.get("kind") or ""), (r.get("result") or "")
        if not kp or not res:
            continue
        if kind == LEDGER_EVAL_KIND:
            ev[kp] = res
        elif kind == LEDGER_DISC_KIND:
            dc[kp] = res
    return {"eval": ev, "disc": dc, "n": len(rows)}


def ledger_load(sdir):
    """进程内缓存的台账解析（同一 sdir 只解析一次）。

    **告警边界**：文件不存在 → 沉默回落（存量课程的正常态，不得刷屏）；
    文件**存在**却取不到任何契约行 → 告警一次（那才是真缺陷：写法不合契约，静默等于没修）。
    """
    key = os.path.abspath(sdir or "")
    if key not in _LEDGER_CACHE:
        rows = parse_assessment_ledger(sdir)
        if not rows and os.path.isfile(os.path.join(sdir or "", LEDGER_FILE)):
            print(f"[warn] 测评台账 {LEDGER_FILE} 存在但未取到任何证据行——"
                  f"需「知识点」与「证据类型」两列的契约表（见 course-schema「测评台账」）。"
                  f"已回落档案「掌握情况」解析。", file=sys.stderr)
        _LEDGER_CACHE[key] = ledger_maps(rows)
    return _LEDGER_CACHE[key]


def parse_task_summaries(sdir):
    """archives/*.md → 任务级总结 [{task, summary, mastery, problem, advice, date, fname}]
    fname = 文件名（去日期后缀），与 task（标题提取的任务名）一起作为任务卡匹配文本——
    档案标题不含知识点时（如仅「讲解」）仍可借文件名中的知识点名正确归属"""
    summaries = []
    adir = os.path.join(sdir, "archives")
    if not os.path.isdir(adir):
        return summaries
    for f in sorted(os.listdir(adir)):
        if not f.endswith(".md"):
            continue
        content = read(os.path.join(adir, f))
        if not content.strip():
            continue
        first = content.splitlines()[0] if content.splitlines() else ""
        # 从标题提取任务名：优先「任务总结 · <名>」，其次「任务 tX（<名>）」
        task = ""
        m = re.search(r"任务总结\s*[·：:]\s*(.+)", first)
        if m:
            task = m.group(1).strip()
        else:
            m = re.search(r"任务\s*t?\d*\s*[（(]\s*([^）()\n]+?)\s*[）)]", first)
            if m:
                task = m.group(1).strip()
        if not task:
            task = re.sub(r"-\d{4}-\d{2}-\d{2}\.md$", "", f)
        def _clean(v):
            # 去档案 Markdown 列表标记与强调符，防泄漏到报告/工作台（如「- **表述位置易混**：…」）
            v = re.sub(r"^[\s\-*\u00b7\u2022`]+", "", v or "")
            return v.replace("**", "").replace("`", "").strip()
        def field(keys):
            for k in keys:
                mm = re.search(rf"{k}[^：:]*[：:]\s*(.+)", content)
                if mm:
                    return _clean(mm.group(1))
            return ""
        summary = field(["学到了什么", "讲解要点"])
        mastery = field(["掌握情况", "掌握度"])
        problem = field(["存在问题", "卡点"])
        advice = field(["学习建议", "建议"])
        eval_txt = field(["评价结论"])
        if eval_txt and not mastery:
            m_rate = re.search(r"(\d+)%", eval_txt)
            mastery = ("测验 " + m_rate.group(1) + "%") if m_rate else ""
            m_kp = re.search(r"卡点=([^；;]+)", eval_txt)
            problem = m_kp.group(1).strip() if m_kp else problem
            m_adv = re.search(r"建议(.+)", eval_txt)
            advice = m_adv.group(1).strip() if m_adv else advice
        if summary or mastery or task:
            d = re.search(r"(\d{4}-\d{2}-\d{2})", f)
            summaries.append({
                "task": task, "summary": summary, "mastery": mastery,
                "problem": problem, "advice": advice,
                "date": d.group(1) if d else "—",
                "fname": re.sub(r"-\d{4}-\d{2}-\d{2}\.md$", "", f),
            })
    return summaries

# ---------- 学习任务清单（学习日历） ----------

def parse_learning_tasks(course_dir):
    """tasks/learning-tasks.md（任务ID|任务名|周次|关联备课包）→ [{id, name, weeks, start, end, spec, kps}]
    知识点从关联备课包学习范围推导；机动/复习行跳过"""
    path = os.path.join(course_dir, "tasks", "learning-tasks.md")
    content = read(path)
    if not content:
        return []
    tasks, header = [], None
    id_i = name_i = week_i = spec_i = None
    for line in content.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        # v1.5.32：任务清单**只收「表头四列契约表」的行**——清单允许附补充表（如
        # 「任务单元知识点归属」），其行同为 `| LT<n> | … |`；沿用上一张表的列索引会把
        # 补充表行当任务行（周次/关联备课包静默取空），任务列表凭空翻倍（14 → 28）。
        if any(k in cells for k in ("任务ID", "任务名", "周次", "关联备课包")):
            if "任务ID" in cells and "任务名" in cells and "周次" in cells:
                header = cells
                id_i = next(j for j, c in enumerate(cells) if "任务ID" in c)
                name_i = next(j for j, c in enumerate(cells) if "任务名" in c)
                week_i = next(j for j, c in enumerate(cells) if "周次" in c)
                spec_i = next((j for j, c in enumerate(cells) if "关联备课包" in c), None)
            else:
                header = None      # 非契约表 → 停止收行，直至下一张契约表出现
            continue
        if header is None or not cells or cells[0].startswith((":", "-")):
            continue
        if len(cells) <= max(id_i, name_i, week_i):   # 行内缺列 → 跳过（「缺列静默取空」仅指可选列）
            continue
        if "机动" in cells[min(id_i, len(cells) - 1)] or "机动" in cells[min(name_i, len(cells) - 1)]:
            continue
        tid = cells[id_i] if id_i < len(cells) else ""
        if not tid or not tid.startswith("LT"):
            continue
        name = cells[name_i] if name_i < len(cells) else ""
        weeks_txt = cells[week_i] if week_i < len(cells) else ""
        raw_spec = (cells[spec_i] if spec_i is not None and spec_i < len(cells) else "")
        spec = norm_spec_value(raw_spec)
        kps = parse_spec_kps(course_dir, spec) if spec else []
        if not spec and name:
            # 二级兜底（v1.5.43 · F14）：单元格**未回填 / 照抄母版示例串 / 占位符**（归一化后为空）
            # 时按**任务名**找同名备课包——任务单元 ↔ 备课包 1:1，故同名即同一单元。命中则**回写
            # spec**：spec 参与 lesson 会话挂载（`meta["topic"] == t["spec"]`，见 build_task），
            # 不回写则数据虽在、会话仍挂不上。只做**同名文件**精确兜底、不做模糊匹配（多命中会错挂）。
            if os.path.isfile(os.path.join(course_dir, "specs", f"{name}.md")):
                fb_kps = parse_spec_kps(course_dir, name)
                if fb_kps:
                    spec, kps = name, fb_kps
                    print(f"[warn] 任务 {tid}（{name}）的「关联备课包」为 {raw_spec.strip()!r}"
                          f"（未回填或照抄了母版示例串），已按任务名兜底到 specs/{name}.md；"
                          f"请回填为纯文本 specs/{name}.md（不加反引号等 Markdown 标记）。",
                          file=sys.stderr)
        if spec and not kps:
            # 零命中必须告警（治「三重静默」）：已给出具体主题却解析不出知识点时，任务页
            # 知识点/进度/会话/成果会同时显示为空且不报错，看起来像「教师还没备课」。
            # **不替换取值**——具体主题与备课包对不上属真实错配，替换会把它掩盖掉。
            _sp = os.path.join(course_dir, "specs", f"{spec}.md")
            _why = "不存在" if not os.path.isfile(_sp) else "缺「学习范围与目标」知识点表"
            print(f"[warn] 任务 {tid}（{name}）的「关联备课包」= {spec!r} 解析不出知识点"
                  f"（specs/{spec}.md {_why}）→ 该任务的知识点/进度/会话/成果将显示为空，"
                  f"请核对备课包与任务清单取值。", file=sys.stderr)
        m = re.search(r"第\s*(\d+)\s*(?:[-~至]\s*(\d+)\s*)?周", weeks_txt)
        start = int(m.group(1)) if m else 0
        end = int(m.group(2) or m.group(1)) if m else 0
        tasks.append({"id": tid, "name": name, "weeks": weeks_txt,
                      "start": start, "end": end, "spec": spec, "kps": kps})
    return tasks


def task_kp_status(kp, quizzes, topics_map, spec_meta=None, feyn=None, sdir=None):
    """知识点状态 → (状态, 正确率显示, 详情)。
    状态（course-schema「知识点类型与掌握判定」）：已掌握 / 初步达成 / 学习中 / 未开始；
    **已掌握 ＋ 初步达成 均计入任务进度**（规则升级不倒退）。"""
    info = kp_mastery(kp, quizzes, topics_map, spec_meta, feyn, sdir)
    return info["status"], info["rate"], info


CARRIER_MANIFEST_NAME = ".carrier-manifest.json"

def read_carrier_manifest(sdir):
    """读学生目录顶层的**安装清单**（v1.5.48；单一事实源 = course-import Step 3.5 写入）。

    无 / 不可读 / 结构非法 → None（**禁静默回退到扫文件名**——回退会把「学生端旧产物」
    重新当成「教师载体」，即 v1.5.47 端到端测验登记的 D2）。"""
    if not sdir:
        return None
    p = os.path.join(sdir, CARRIER_MANIFEST_NAME)
    if not os.path.isfile(p):
        return None
    try:
        d = json.loads(read(p))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("carriers"), list):
        return None
    return d


def carrier_present(sdir, unit="", kps=None):
    """v1.5.48：该学习单元是否有**教师载体**已就位 = **安装清单**是否含该单元条目。

    判据（单一事实源 = `.carrier-manifest.json`，由 course-import Step 3.5 写入）：
      · **无清单 → False**（存量课程未走新安装流程 / 学生端旧产物 —— **不冒充**教师载体）
      · 清单条目 `unit` 命中该任务名（精确或互为子串；折叠空白）→ True
      · 或清单条目 `kps` 与该任务知识点有交集 → True（逐知识点粒度载体）

    ⚠️ **不扫文件名**——这是与旧实现的关键差别。旧实现按「文件名前缀」匹配，
    而写入端 `safe_name` 会把 `/ \\ : * ? " < > |` 替换为 `-`、读取端只折叠空白
    → **两套归一化不同源**，知识点名含 `/`（如 `循环 for/while`）时**有载体却判 false**
    （D1：任务页空态与材料区同页自相矛盾）。改读清单后该耦合彻底断开。
    """
    man = read_carrier_manifest(sdir)
    if man is None:
        return False

    def _key(x):
        return re.sub(r"\s+", "", x or "")

    u = _key(unit)
    ks = {_key(k) for k in (kps or []) if k}
    for e in man.get("carriers") or []:
        if not isinstance(e, dict):
            continue
        eu = _key(e.get("unit") or "")
        if u and eu and (eu == u or u in eu or eu in u):
            return True
        if ks:
            ek = {_key(k) for k in (e.get("kps") or []) if k}
            if ek & ks:
                return True
    return False


def compute_task_progress(tasks, quizzes, topics_map, spec_meta=None, feyn=None, sdir=None):
    """任务进度：每任务 {done, total, percent, status, kps:[{name, status, rate, grade, type, gate, n, note}]}
    kps 每项附掌握状态（已掌握/初步达成/学习中/未开始）与详情；**已掌握 ＋ 初步达成 均计入 done**
    （v1.5.18 不倒退口径），与掌握度区（compute_mastery）同口径"""
    out = []
    for t in tasks:
        statuses, done = [], 0
        for kp in t["kps"]:
            st, rate, info = task_kp_status(kp, quizzes, topics_map, spec_meta, feyn, sdir)
            statuses.append({"name": kp, "status": st, "rate": rate,
                             "grade": grade_of(rate) if rate.endswith("%") else "",
                             "type": info["type"], "gate": info["gate"],
                             "n": info["n"], "note": info["note"]})
            if st in ("已掌握", "初步达成"):
                done += 1
        total = len(t["kps"])
        # v1.5.43（F14）：判据由「spec 字符串非空」改为「是否解析出知识点」——污染取值（反引号 /
        # 照抄母版示例串）非空但知识点为空时，原判据会判成「已备课 → 未开始」，而前端按 D.total
        # 显示「待备课」、按 D.kps.length 显示「尚未关联」→ **同页三种说法自相矛盾**。
        # spec_ok 由后端唯一判定（true = 已备课且知识点可解析），前端不再二次推导。
        spec_ok = bool(total)
        if not spec_ok:
            status = "待备课"
        elif done == total:
            status = "已完成"
        elif done:
            status = "进行中"
        else:
            status = "未开始"
        # v1.5.48：carrier_ok 同族判据——**安装清单**是否含该单元（教师载体已就位）。
        # 载体由教师端备课期生成、导入时由 course-import Step 3.5 安装并**写下清单**（契约见
        # course-schema §二·C）。**后端唯一判定、前端一律读后端**（与 spec_ok 同理，禁二次推导）
        # ——前端若自行扫描会与判据漂移，且无法区分「教师载体」与「学生端旧产物」（D2）。
        carrier_ok = carrier_present(sdir, t["name"], t["kps"])
        out.append({"id": t["id"], "name": t["name"], "weeks": t["weeks"], "spec": t["spec"],
                    "spec_ok": spec_ok, "carrier_ok": carrier_ok,
                    "kps": statuses, "done": done, "total": total,
                    "percent": round(done / total * 100) if total else 0,
                    "status": status})
    return out


def _topic_key(v):
    """主题比较键：只剥 Markdown 标记与空白，**不剥 `.md`、不按斜杠分段**——
    备课主题本身可能含 `/`（如「循环 for/while」），分段会把主题名截断。"""
    return re.sub(r"\s+", "", _SPEC_MARK_RE.sub("", (v or "").strip()))


def session_matches_task(meta, t):
    """会话 ↔ 任务 挂载判据（v1.5.43 · F14：**单点定义**，build_task 与 map_session_to_task 共用）

    · lesson：备课主题与任务「关联备课包」经**同一归一化**后严格相等；任务未备课（知识点未知）
      则不挂载任何 lesson 会话。原实现两处各写一遍（`not t["spec"] or topic != t["spec"]` 与
      `t["spec"] == topic`），而同一循环里 self/review 走 kp_match —— **两种口径并存**。
    · self/review：按任务知识点包含匹配（`effective_kps` 对待备课任务回落任务名）。
    """
    stype, topic = meta.get("type"), meta.get("topic") or ""
    if stype == "lesson":
        spec = norm_spec_value(t.get("spec"))
        if not spec:
            return False
        return _topic_key(topic) == _topic_key(spec)
    return any(kp_match(kp, topic) for kp in effective_kps(t))


def map_session_to_task(sessions, tasks):
    """会话→任务映射：**统一走 session_matches_task**（lesson 按备课主题、self/review 按知识点）"""
    result = {t["id"]: [] for t in tasks}
    for s in sessions:
        m = next((t for t in tasks if session_matches_task(s, t)), None)
        if m:
            result[m["id"]].append(s)
    return result


# ---------- 碎片式 / 时间线 ----------

def parse_fragments(log_md):
    """[专项]/[答疑]/[载体自查]/[待复核] 行 → [{kind, content, time}]（最近 10 条）
    [载体自查] 为 v1.5.16 之前的历史数据，仍**兼容解析**（碎片式区呈现），新流程**不再产生**；
    [待复核]（v1.5.19）= 审校出口的**上报通道**（内容降级 / 题目剔除时写入），碎片式区可见、报告不参与统计。"""
    frags = []
    for line in log_md.splitlines():
        # v1.5.21：判据统一走 `line_marks`（原为 `in` 子串判定，与 `is_fragment_line` 不同源
        # → 行首有列表符 `-` 时两侧判定相反：一边收进碎片区、一边混进统计）
        marks = line_marks(line)
        if "专项" in marks:
            kind = "专项直达"
        elif "答疑" in marks:
            kind = "自由答疑"
        elif "载体自查" in marks:
            kind = "载体自查"
        elif "待复核" in marks:
            kind = "待复核"
        else:
            continue
        tm = re.search(r"\[(\d{4}-\d{2}-\d{2}[^\]]*)\]", line)
        content = strip_marks(line)[:60]
        frags.append({"kind": kind, "content": content,
                      "time": tm.group(1).strip() if tm else "—"})
    return frags[-10:]

def parse_session_timeline(log_md, stype, topic, kps=None, date=None):
    """本会话 learning-log 记录 → [{time, text}]（按时间降序，最近 20 条）
    - lesson：排除 [self]/[review]/[专项]/[答疑]/[载体自查]；「任务[本主题]完成」行按主题匹配；无前缀行（测验/讲解/讨论）按本次会话知识点匹配
    - self/review：只保留 [self]/[review] 标记行，且内容匹配会话主题（知识点）
    - date（会话日期）：早于该日期的旧轮次记录（同主题）不进入本会话时间线"""
    kps = kps or []
    items = []
    for line in log_md.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        # 会话日期过滤：早于本次会话日期的旧轮次记录（含同主题）不进入时间线
        if date:
            tm_line = re.search(r"\[(\d{4}-\d{2}-\d{2})", s)
            if tm_line and tm_line.group(1) < date:
                continue
        ls = s.lstrip()
        if stype == "lesson":
            if is_session_mark_line(s) or is_fragment_line(s):   # v1.5.20：统一判据
                continue
            m = TASK_DONE_RE.search(s)
            if m:
                if m.group(1).strip() != topic:
                    continue
            else:
                # 无前缀行：测验行按「范围」匹配会话知识点；其他行（讲解/讨论）按知识点名包含匹配
                m_range = re.search(r"范围[:：]([^\s正确率]+)", s)
                if m_range:
                    rng = m_range.group(1).strip()
                    if not any(kp_match(rng, kp) or kp_match(kp, rng) for kp in kps):
                        continue
                else:
                    if not any(kp in s for kp in kps):
                        continue
        elif stype == "self":
            if "self" not in line_marks(s):   # v1.5.20：统一判据
                continue
            if not kp_match(topic, s):
                continue
        elif stype == "review":
            if "review" not in line_marks(s):   # v1.5.20：统一判据
                continue
            if not kp_match(topic, s):
                continue
        tm = re.search(r"\[(\d{4}-\d{2}-\d{2}[^\]]*)\]", s)
        text = strip_marks(s)
        if not text:
            continue
        items.append({"time": tm.group(1).strip() if tm else "—", "text": text[:80]})
    items.sort(key=lambda x: x["time"] if x["time"] != "—" else "", reverse=True)
    return items[:20]

# ---------- 学习成果 ----------

def list_reports(sdir, stype=None, topic=None):
    """reports/*.md → [{fname, level, date, content}]（可选按会话类型/主题过滤，新在前）"""
    rdir = os.path.join(sdir, "reports")
    reports = []
    if not os.path.isdir(rdir):
        return reports
    files = sorted(os.listdir(rdir), key=lambda x: date_first_key(os.path.join(rdir, x)), reverse=True)
    for f in files:
        if not f.endswith(".md"):
            continue
        base = f
        # 报告类型按文件名前缀精确判定（course-schema 文件名约定：
        # 学习单元级报告-<学习单元名>-<日期> / 自由学习学习报告-<日期> / 复习学习报告-<日期> / 学习效果报告-<任务名>-<日期>）
        # 用 startswith 而非子串包含，避免任务名含「复习/自由学习」字样的任务级报告误判
        if f.startswith("学习单元级"):
            level = "学习单元级"
        elif f.startswith("自由学习"):
            level = "自由学习"
        elif f.startswith("复习"):
            level = "复习"
        else:
            level = "任务级"
        # 会话类型过滤：lesson 排除自由/复习；self 只要自由；review 只要复习
        if stype == "lesson" and level in ("自由学习", "复习"):
            continue
        if stype == "self" and level != "自由学习":
            continue
        if stype == "review" and level != "复习":
            continue
        d = re.search(r"(\d{4}-\d{2}-\d{2})", base)
        reports.append({"fname": base, "level": level,
                        "date": d.group(1) if d else "—",
                        "content": read(os.path.join(rdir, f))[:8000]})
    return reports[:8]

def list_contents(sdir, kb_fp="", limit=None):
    """*.html → [{fname, kind, isAnim, date, rel, fresh}]（新在前）

    kind 统一为「讲解与演示」（入口统一命名，v1.5.4）；isAnim 供模板做样式分支
    （讲义 HTML 蓝 / 动画 HTML 琥珀），按文件名 `-动画-` 判定。
    fresh（v1.5.18）："fresh" 指纹一致 ｜ "stale" 知识库已更新、材料可能过期 ｜ "unknown" 未登记指纹。

    v1.5.21：**默认不截断**（原 `[:8]` 发生在「按学习单元归并」**之前** → 第 9 份及以后的材料
    永远进不了材料区，材料越多丢得越多）。归并本身已按学习单元收敛，展示条目可控；
    需要限制时由调用方显式传 `limit`。"""
    cdir = sdir
    contents = []
    if not os.path.isdir(cdir):
        return contents
    files = sorted(os.listdir(cdir), key=lambda x: date_first_key(os.path.join(cdir, x)), reverse=True)
    for f in files:
        if not f.endswith(".html"):
            continue
        # 排除工作台页面（总览/任务工作台/会话工作台），只列学习材料（讲解/动画 HTML）
        if f in ("learning-workspace.html",) or re.match(r"LT\d+\.html$", f) or re.match(r"(lesson|self|review)-.+\.html$", f):
            continue
        d = re.search(r"(\d{4}-\d{2}-\d{2})", f)
        contents.append({"fname": f,
                         "kind": "讲解与演示",
                         "isAnim": "-动画-" in f,
                         "date": d.group(1) if d else "—",
                         "rel": f"{f}",
                         "fresh": carrier_freshness(f, sdir, kb_fp)})
    return contents[:limit] if limit else contents

# ---------- 学习材料按学习单元归并（v1.5.13） ----------

CARRIER_STEM_RE = re.compile(r"-(动画|讲义)-\d{4}-\d{2}-\d{2}\.html$")

def carrier_stem(fname):
    """材料文件名 → 前缀（`<知识点>` 或 `<备课主题>`）；非本约定形态则返回去扩展名的原名"""
    return CARRIER_STEM_RE.sub("", fname or "") if CARRIER_STEM_RE.search(fname or "") \
        else os.path.splitext(fname or "")[0]

def content_unit(fname, topics_map):
    """材料文件名 → 归属**学习单元**（v1.5.13）：
    ① 前缀 = 某学习单元名 → 该单元（整体学习载体）；
    ② 否则按该材料的**知识点前缀**经 topics_map 反查所属单元（历史逐知识点载体）；
    ③ 都匹配不上 → ""（无单元归属，单独成条）。"""
    stem = carrier_stem(fname)
    if stem in (topics_map or {}):
        return stem
    for unit, kps in (topics_map or {}).items():
        if any(kp and kp in stem for kp in kps):
            return unit
    return ""

def merge_unit_contents(items, unit=""):
    """同一学习单元的材料**归并为一条**（v1.5.13「所有内容按整体学习处理」）。

    整体学习口径 = **一个学习单元一条材料**：单元内的**整体学习载体**（前缀 = 单元名）为首项，
    其余（历史逐知识点载体）作为 `group` 子项——**不删除文件**，仍可「在本页打开」回看。
    单元内只有逐知识点载体（未迁移的存量课程）时同样只归并为一条：呈现口径统一，
    材料区不再按知识点碎片化铺开。返回 [] 或 [一条]。"""
    if not items:
        return []
    # 先**摊平**再归并（并去重）：上游（会话页）可能已归并过，其 group 子项必须一并带过来，
    # 否则本级归并会把 `group` 丢掉——归并需具备**幂等/可结合**性（会话 → 任务 → 总览 逐级汇合）
    flat, seen = [], set()
    for c in items:
        members = c.get("group") or [c]
        for m in members:
            key = m.get("rel") or m.get("fname")
            if key in seen:
                continue
            seen.add(key)
            flat.append({"fname": m.get("fname", ""), "rel": m.get("rel", m.get("fname", "")),
                         "isAnim": m.get("isAnim", False), "date": m.get("date", "—"),
                         "kind": c.get("kind", "讲解与演示"),
                         "fresh": m.get("fresh", "unknown")})
    items = flat
    primary = next((c for c in items if unit and carrier_stem(c["fname"]) == unit), None) or items[0]
    ordered = [primary] + [c for c in items if c is not primary]
    group = [{"fname": c["fname"], "rel": c["rel"], "isAnim": c["isAnim"],
              "date": c["date"], "fresh": c.get("fresh", "unknown"),
              "legacy": carrier_stem(c["fname"]) != unit} for c in ordered]
    return [dict(primary, unit=unit or "", group=group)]

def merge_contents_by_unit(items, topics_map):
    """课程级材料列表 → **按学习单元各一条**（课程总览口径，v1.5.13）"""
    buckets, order = {}, []
    for c in items:
        u = content_unit(c["fname"], topics_map) or c["fname"]
        if u not in buckets:
            buckets[u] = []
            order.append(u)
        buckets[u].append(c)
    out = []
    for u in order:
        out.extend(merge_unit_contents(buckets[u], u if u in (topics_map or {}) else ""))
    return out

# ---------- 渲染 ----------

def plugin_version():
    """学习端专家包版本（v1.5.25 · 页脚版本动态化）。

    单一事实源 = `<包根>/.codebuddy-plugin/plugin.json` 的 `version`。
    源码位与 cache 安装位目录同构（scripts → learning-platform → skills → <包根>），故可用相对路径定位。
    读取失败返回 ""（由 render 回退为「—」）——版本是展示信息，绝不因它中断渲染。
    """
    try:
        root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
        meta = json.loads(read(os.path.join(root, ".codebuddy-plugin", "plugin.json"), "{}"))
        return str(meta.get("version", "")).strip()
    except Exception:
        return ""


def render(out, data, template_name):
    tdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "templates")
    template = read(os.path.join(tdir, template_name))
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    rendered = template.replace("/*__WORKSPACE_DATA__*/{}", payload)
    # v1.5.25：页脚版本动态注入（模板只留 {{SYS_VERSION}} 占位，禁止写死版本号）
    rendered = rendered.replace("{{SYS_VERSION}}", plugin_version() or "—")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(rendered)
    return out

# ---------- 公共上下文 ----------

def load_context(course_dir, sid):
    manifest = json.loads(read(os.path.join(course_dir, "manifest.json"), "{}"))
    course_name = manifest.get("course_name", os.path.basename(course_dir))
    sdir = os.path.join(course_dir, "students", sid)
    log_all = read(os.path.join(sdir, "learning-log.md"))
    profile = read(os.path.join(sdir, "profile.md"))
    arch = read(os.path.expanduser("~/.workbuddy/student-profile.md"))
    m_name = re.search(r"姓名[^：:]*[：:]\s*([^\s（(]+)", arch)
    student_name = m_name.group(1) if m_name else ""
    warn_sid_mismatch(arch, sid, "工作台")
    # v1.5.32：限定在偏好表内按行标签取「存储值」，禁止跨行贪婪（旧式会吃掉下文正文）。
    # 取值口径与 report/scripts/generate_report.py 成对（那边取中文名，此处取存储值 ID）。
    prefs_section = profile.split("## 边界提示")[0] if "## 边界提示" in profile else profile
    warn_pref_missing(prefs_section, os.path.join(sdir, "profile.md"))
    route, _route_zh = pref_row(prefs_section, "学习路线")
    route = route or "standard"
    topics = list(manifest.get("specs", []))
    if not topics:
        topics = [os.path.splitext(os.path.basename(f))[0]
                  for f in glob.glob(os.path.join(course_dir, "specs", "*.md"))]
    # 清洗 manifest 中带前缀的 spec 路径（specs/xxx.md → xxx）：v1.5.43 起与 parse_learning_tasks
    # 同走 norm_spec_value（此前只 replace 前缀后缀、不剥反引号，两处口径不一致）
    topics = [x for x in (norm_spec_value(t) for t in topics) if x]
    topics_map = {t: parse_spec_kps(course_dir, t) for t in topics}
    topics_map = {k: v for k, v in topics_map.items() if v}
    # v1.5.18：知识点类型（specs「类型」列，缺省按教学目标动词推断）· 知识库指纹（材料新鲜度）· 费曼定性证据
    spec_meta = {}
    for t in topics:
        spec_meta.update(parse_spec_kp_meta(course_dir, t))
    return {
        "course_dir": course_dir, "sid": sid, "sdir": sdir,
        "course_name": course_name, "student_name": student_name, "route": route,
        "log_all": log_all, "topics": topics, "topics_map": topics_map,
        "spec_meta": spec_meta, "kb_fp": kb_fingerprint(course_dir),
        "feyn": parse_feynman_results(log_all),
    }

# ---------- 课程框架（默认模式） ----------

def build_course(ctx):
    sdir = ctx["sdir"]
    quizzes = parse_quizzes(ctx["log_all"])
    kps = collect_kps(ctx["course_dir"], ctx["topics"])
    mastery_grid = compute_mastery(kps, quizzes, ctx["topics_map"], ctx["spec_meta"], ctx["feyn"], ctx["sdir"])
    reports = list_reports(sdir)

    # 总览碎片式学习：仅显示未归属到任何学习任务知识点的（已归属的在学习任务工作台显示）
    learning_tasks = parse_learning_tasks(ctx["course_dir"])
    # 2026-10-29：粒度声明已废止 → 原「声明 ↔ 形态」一致性告警**取消**（无声明可比对）。
    #   任务形态仍由 is_unit_stage1_task / split_kps 识别，兼容存量逐知识点任务表。
    all_task_kps = set()
    for lt in learning_tasks:
        all_task_kps.update(effective_kps(lt))
    unassigned_frags = [f for f in parse_fragments(ctx["log_all"])
                        if not any(kp_match(kp, f["content"]) for kp in all_task_kps)]

    now = datetime.now()
    contents = merge_contents_by_unit(list_contents(sdir, ctx["kb_fp"]), ctx["topics_map"])
    base = {
        "student_name": ctx["student_name"], "student_id": ctx["sid"],
        "course_name": ctx["course_name"], "route": ctx["route"],
        "updated": now.strftime("%Y-%m-%d %H:%M"),
        "mastery_grid": mastery_grid,
        "reports": reports,
        "contents": contents,
        "fragments": unassigned_frags,
        # v1.5.18：待巩固清单（派生重算）· 过期材料计数（知识库指纹不一致）
        "pending": pending_consolidation(kps, quizzes, ctx["topics_map"], ctx["spec_meta"], ctx["feyn"], ctx["sdir"]),
        "stale_count": len(stale_materials(sdir, ctx["kb_fp"])),   # v1.5.20：全量（不受材料列表 8 条截断影响）
    }

    # 学习任务列表主轴（学习日历）；无学习任务清单 → 回退会话列表
    if learning_tasks:
        progress = compute_task_progress(learning_tasks, quizzes, ctx["topics_map"], ctx["spec_meta"], ctx["feyn"], ctx["sdir"])
        task_cards = [{
            "id": p["id"], "name": p["name"], "weeks": p["weeks"],
            "kps_count": p["total"], "done": p["done"], "total": p["total"],
            "percent": p["percent"], "status": p["status"],
            "file": f"{p['id']}.html",
        } for p in progress]
        done_tasks = len([t for t in task_cards if t["status"] == "已完成"])
        base.update({
            "mode": "task",
            "tasks": task_cards,
            "done_tasks": done_tasks, "total_tasks": len(task_cards),
            "percent": round(done_tasks / len(task_cards) * 100) if task_cards else 0,
        })
        return base

    # 回退：学习会话列表（无学习任务清单的课程）
    sessions = []
    sess_dir = os.path.join(sdir, "sessions")
    if os.path.isdir(sess_dir):
        files = sorted(os.listdir(sess_dir), key=lambda x: date_first_key(os.path.join(sess_dir, x)), reverse=True)
        for f in files:
            if not f.endswith(".md"):
                continue
            meta = parse_session_meta(f)
            if not meta:
                continue
            chain = parse_session_chain(os.path.join(sess_dir, f))
            total = chain["total"] or len(chain["tasks"])
            cur = chain["cur"]
            status = chain["status"] or ("已完成" if total and cur > total else "进行中")
            done = total if status == "已完成" else max(0, cur - 1)
            html_file = f[:-3] + ".html"
            sessions.append({
                "title": meta["topic"],
                "type": meta["type"],  # lesson/self/review
                "date": meta["date"],
                "file": html_file,
                "exists": os.path.isfile(os.path.join(sess_dir, html_file)),
                "done": done, "total": total, "status": status,
            })
    total_s = len(sessions)
    done_s = len([s for s in sessions if s["status"] == "已完成"])
    base.update({
        "mode": "session",
        "sessions": sessions,
        "total_sessions": total_s, "done_sessions": done_s,
        "percent": round(done_s / total_s * 100) if total_s else 0,
    })
    return base

# ---------- 会话工作台（--session 模式） ----------

def build_session_data(ctx, session_file):
    """构建单会话工作台数据（任务链/掌握度/成果/日志）——任务详情页内嵌 + --session 调试共用
    失败（文件名无法识别 / 会话记录文件不存在）返回 None"""
    sdir = ctx["sdir"]
    sess_path = os.path.join(sdir, "sessions", session_file)
    meta = parse_session_meta(session_file)
    if not meta or not os.path.isfile(sess_path):
        return None
    stype, topic, date = meta["type"], meta["topic"], meta["date"]
    chain = parse_session_chain(sess_path)
    quizzes = parse_quizzes(ctx["log_all"])
    summaries = parse_task_summaries(sdir)

    # 任务链
    raw_tasks = []
    if stype == "lesson":
        task_files = sorted(glob.glob(os.path.join(sdir, "learning-tasks", f"{topic}-*.md")),
                            key=date_first_key, reverse=True)
        if task_files:
            raw_tasks = parse_tasklist(task_files[0])
    if not raw_tasks and chain["tasks"]:
        raw_tasks = [{"name": t["name"], "type": "", "kp": ""} for t in chain["tasks"]]

    # 进度
    total = len(raw_tasks)
    if stype == "lesson":
        done_n = set()
        # 按行首时间戳过滤（learning-log 为纯行格式，无节标题）：
        # 仅统计时间戳 ≥ 本次会话日期的「任务[备课主题] N/M 完成」记录，
        # 避免同一备课主题旧轮次记录污染本次进度
        for line in ctx["log_all"].splitlines():
            tm = re.match(r"\[\s*(\d{4}-\d{2}-\d{2})", line)
            if tm and tm.group(1) < meta["date"]:
                continue
            m = TASK_DONE_RE.search(line)
            if m and m.group(1).strip() == topic:
                done_n.add(int(m.group(2)))
        done = len([n for n in done_n if 1 <= n <= total])
        current = min([i for i in range(1, total + 1) if i not in done_n], default=total + 1)
    else:
        if chain["status"] == "已完成":
            done = total
            current = total + 1
        else:
            done = max(0, chain["cur"] - 1)
            current = chain["cur"] if total else 1

    # 本次会话知识点（掌握度矩阵）
    if stype == "lesson":
        kps = parse_spec_kps(ctx["course_dir"], topic)
        if not kps:
            kps = []
            for t in raw_tasks:
                kv = (t.get("kp") or "").strip()
                if kv and kv != "覆盖全部知识点":
                    kps.extend(split_kps(kv))
            kps = list(dict.fromkeys(kps))  # 去重保序（整体学习任务含多知识点）
    else:
        kps = [kp for kp in collect_kps(ctx["course_dir"], ctx["topics"]) if kp_match(kp, topic)]
    mastery_grid = compute_mastery(kps, quizzes, ctx["topics_map"], ctx["spec_meta"], ctx["feyn"], ctx["sdir"])

    # 组装任务链（任务卡挂总结/掌握度）
    taskchain = []
    # 档案→任务卡匹配：kp 优先（档案标题+文件名做匹配文本、去空格后子串>词根），
    # 候选取日期最新；匹配不上不挂载（显示空态），避免泛化任务名（如仅「讲解」）把所有卡串到同一档案
    def _sum_txt(x):
        return ((x.get("task", "") or "") + " " + (x.get("fname", "") or "")).strip()
    def _ns(s):
        return re.sub(r"\s+", "", s or "")
    # 单元级活动档案信号词：阶段1（逐知识点）卡的词根弱匹配必须排除此类档案，
    # 否则备课包名/任务名的短词根（如「变量」）会把问题讨论/费曼/测验档案误挂到讲解卡
    def _is_unit_archive(x):
        t = _ns(_sum_txt(x))
        return any(w in t for w in UNIT_ARCHIVE_WORDS)
    for i, t in enumerate(raw_tasks, 1):
        st = "done" if i < current else ("current" if i == current else "pending")
        kp_v = (t.get("kp") or "").strip()
        name_v = (t.get("name") or "").strip()
        s = None
        if kp_v and kp_v != "覆盖全部知识点":
            _parts = split_kps(kp_v)  # 整体学习任务写多知识点（/ 分隔）→ 任一命中即候选
            cands = [x for x in summaries if any(_ns(p) and _ns(p) in _ns(_sum_txt(x)) for p in _parts)]
            if not cands:
                # 词根弱匹配：仅限阶段1 档案（排除问题讨论/费曼/测验等单元级档案，防跨任务串味）
                cands = [x for x in summaries if not _is_unit_archive(x) and any(kp_match(p, _sum_txt(x)) for p in _parts)]
            if cands:
                s = max(cands, key=lambda x: x.get("date", "") or "")
        else:
            # 阶段2 单元级/无知识点卡：按任务名匹配（档案标题或文件名含任务名）
            ns = _ns(name_v)
            cands = [x for x in summaries if ns and (ns in _ns(_sum_txt(x)) or _ns(_sum_txt(x)) in ns)]
            if cands:
                s = max(cands, key=lambda x: x.get("date", "") or "")
        card = {
            "name": t["name"], "type": t.get("type", ""), "kp": t.get("kp", ""), "status": st,
            "summary": s["summary"] if s else "",
            "mastery": s["mastery"] if s else "",
            "problem": s["problem"] if s else "",
            "advice": s["advice"] if s else "",
        }
        _kps = split_kps(t.get("kp", ""))
        _unit = is_unit_stage1_task(t.get("name", ""))
        card["kps"], card["unit_stage1"] = _kps, _unit
        # 整体学习阶段1 任务：≤2 个知识点直接列名（+ 连接），>2 个显示计数（全量见「知识点掌握度」区）
        card["kp_display"] = (" + ".join(_kps) if len(_kps) <= 2 else f"整体学习（{len(_kps)} 个知识点）") \
            if (_unit and len(_kps) > 1) else (t.get("kp", "") or "")
        if not card["mastery"]:
            kp_for_match = t.get("kp", "")
            if kp_for_match == "覆盖全部知识点":
                # 阶段2 任务：精确匹配单元级测验（range=学习单元名），避免 kp_match 词根误匹配知识点测验
                hits = [q for q in quizzes if q["rate"] != "—" and q["range"] == topic]
            elif kp_for_match:
                _parts = split_kps(kp_for_match)
                hits = [q for q in quizzes if q["rate"] != "—" and any(kp_match(q["range"], p) for p in _parts)]
            else:
                hits = []
            if hits:
                r = hits[-1]["rate"]
                card["mastery"] = f"测验 {r} {grade_of(r)}"
        taskchain.append(card)

    now = datetime.now()
    type_zh = {"lesson": "备课包学习", "self": "自由学习", "review": "复习回看"}.get(stype, stype)

    # 学习材料按本会话过滤（lesson 用备课主题知识点集、self/review 用会话主题知识点匹配文件名）——
    # 会话成果区/任务页材料区只显示本会话相关的讲解/动画，避免全库材料泄漏进无关任务
    # v1.5.40：补传 kb_fp——原实现不传（走默认空串）→ 与载体注入的指纹恒不相等，
    # 会话快照内所有材料的 fresh 一律落成 unknown，并经任务页快照直接呈现（姊妹缺陷，见 refresh_fresh）
    cand_contents = list_contents(sdir, ctx["kb_fp"])
    if cand_contents:
        cnames = [n for n in kps if n]
        if not cnames:
            cnames = [topic]
        sess_contents = [c for c in cand_contents
                         if any(kp_match(n, c["fname"]) for n in cnames)]
    else:
        sess_contents = []

    data = {
        "student_name": ctx["student_name"], "student_id": ctx["sid"],
        "course_name": ctx["course_name"],
        "updated": now.strftime("%Y-%m-%d %H:%M"),
        "session_type": type_zh, "topic": topic, "date": date,
        "total": total, "done": done,
        "percent": round(done / total * 100) if total else 0,
        "current_name": (f"任务 {current}/{total}：{raw_tasks[current - 1]['name']}"
                         if 0 < current <= total else "已全部完成"),
        "taskchain": taskchain,
        "mastery_grid": mastery_grid,
        "reports": list_reports(sdir, stype),
        "contents": merge_unit_contents(sess_contents, topic),
        "timeline": parse_session_timeline(ctx["log_all"], stype, topic, kps, meta["date"]),
        # v1.5.21：补 stale_count（会话页 #staleTip 汇总提示的数据源；此前只有总览页与任务页有）
        "stale_count": len(stale_materials(sdir, ctx["kb_fp"])),
        "home": "learning-workspace.html",
    }
    return data

def build_session(ctx, session_file):
    """--session 调试模式：生成独立会话工作台 HTML 文件
    （学习端正常路径不再生成独立会话文件——会话内容内嵌学习任务工作台 LT*.html 的会话栏目）"""
    data = build_session_data(ctx, session_file)
    if data is None:
        meta = parse_session_meta(session_file)
        if not meta:
            print(f"❌ 会话文件名无法识别（应为 lesson/self/review-<主题>-<日期>.md）: {session_file}")
        else:
            print(f"❌ 会话记录文件不存在: {os.path.join(ctx['sdir'], 'sessions', session_file)}")
        sys.exit(1)
    return data

# ---------- 学习任务详情（--task 模式） ----------

def build_task(ctx, task_id):
    tasks = parse_learning_tasks(ctx["course_dir"])
    t = next((x for x in tasks if x["id"] == task_id), None)
    if not t:
        print(f"❌ 学习任务不存在: {task_id}（请先在学习日历中构建该学习任务）")
        sys.exit(1)
    quizzes = parse_quizzes(ctx["log_all"])
    progress = compute_task_progress([t], quizzes, ctx["topics_map"], ctx["spec_meta"], ctx["feyn"], ctx["sdir"])[0]

    # 会话记录：lesson 按关联备课包匹配；self/review 按任务知识点包含匹配
    sessions = []
    sess_dir = os.path.join(ctx["sdir"], "sessions")
    if os.path.isdir(sess_dir):
        files = sorted(os.listdir(sess_dir), key=lambda x: date_first_key(os.path.join(sess_dir, x)), reverse=True)
        for f in files:
            if not f.endswith(".md"):
                continue
            meta = parse_session_meta(f)
            if not meta:
                continue
            # v1.5.43：挂载判据单点定义（session_matches_task）——与 map_session_to_task 同一函数
            if not session_matches_task(meta, t):
                continue
            sdata = build_session_data(ctx, f)
            if sdata is None:
                continue
            html_file = f[:-3] + ".html"
            sessions.append({
                "title": meta["topic"], "type": meta["type"], "date": meta["date"],
                "file": html_file,
                "exists": os.path.isfile(os.path.join(sess_dir, html_file)),
                "done": sdata["done"], "total": sdata["total"],
                "status": "已完成" if sdata["total"] and sdata["done"] >= sdata["total"] else "进行中",
                "data": sdata,  # 内嵌完整会话数据（任务链/掌握度/成果/日志），供任务页会话栏目渲染
            })

    # 本任务相关报告与内容（学习任务工作台只显示与本次学习相关的内容）：
    # 报告 = 映射会话的报告并集（各会话已按会话类型过滤，如 review 任务页只列复习报告）
    # 内容 = 映射会话的内容并集；无会话时按任务知识点匹配内容（讲解/动画文件名含知识点名）
    task_reports, seen_r = [], set()
    for s in sessions:
        for r in (s.get("data") or {}).get("reports", []):
            if r["fname"] not in seen_r:
                seen_r.add(r["fname"])
                task_reports.append(r)
    # 学习材料按**学习单元归并为一条**（v1.5.13）——单元名取备课包名（spec 去目录与扩展名），无则回退任务名
    unit = os.path.splitext(os.path.basename(t.get("spec") or ""))[0] or t.get("name", "")
    # 材料来源 = **会话快照 ∪ 目录现状**（v1.5.18 修正）：
    #   ① 会话快照决定「哪些材料属于本任务」，但它记录的是**生成时**的新鲜度，且**不含此后新生成的材料**；
    #   ② 目录扫描（list_contents）反映现状，且带**当前**知识库指纹（fresh/stale）。
    #   故：快照项一律用目录扫描重算 fresh（实时），并把「文件名命中本任务知识点 / 学习单元」的目录新增项并入，
    #   避免「新生成的载体在任务页看不到」与「过期状态停留在旧快照」。
    kp_names = [k["name"] for k in progress["kps"]] or effective_kps(t)
    scan = {c["rel"]: c for c in list_contents(ctx["sdir"], ctx["kb_fp"])}
    task_contents, seen_c = [], set()
    for s in sessions:
        for c in (s.get("data") or {}).get("contents", []):
            if c["rel"] in seen_c:
                continue
            seen_c.add(c["rel"])
            # v1.5.40：顶层与 group 成员**一并**按目录现状重算 fresh（只刷顶层时刷新值会被归并丢弃）
            task_contents.append(refresh_fresh(c, scan, ctx["sdir"], ctx["kb_fp"]))
    for rel, c in scan.items():
        if rel in seen_c:
            continue
        if any(kp_match(k, c["fname"]) for k in (kp_names + [unit])):
            seen_c.add(rel)
            task_contents.append(c)
    if not task_contents:
        # 待备课任务（知识点未知）回落任务名兜底，材料不因「无 kps」而丢失
        for c in scan.values():
            if any(kp_match(kp, c["fname"]) for kp in kp_names):
                task_contents.append(c)

    # 本任务碎片式学习（[专项]/[答疑] 按知识点归属本任务知识点；待备课任务回落任务名兜底）
    task_fragments = [f for f in parse_fragments(ctx["log_all"])
                      if any(kp_match(kp, f["content"]) for kp in kp_names)]

    # 目标测评结果（archives 任务级总结「掌握情况」中的「目标测评 全部达成/部分达成/未达成」；兼容历史旧标签 全部理解/部分理解/需要重新讲解）
    # 匹配文本 = 档案标题任务名 + 文件名；匹配与任务卡挂载同语义：完整知识点（去空格）命中优先，
    # 避免备课包名短词根（如「变量」）让后置档案覆盖其他知识点的测评结果；仅完整匹配落空时才用词根（且排除单元级活动档案）
    def _sum_txt(x):
        return ((x.get("task", "") or "") + " " + (x.get("fname", "") or "")).strip()
    def _ns2(s):
        return re.sub(r"\s+", "", s or "")
    def _is_unit_arch2(x):
        t = _ns2(_sum_txt(x))
        return any(w in t for w in UNIT_ARCHIVE_WORDS)
    eval_map = {}         # 回退值（完整命中 / 词根兜底）
    detail_map = {}       # 明细命中（整体学习）——优先级高于回退值，不被回退覆盖
    EVAL_WORDS = "全部达成|部分达成|未达成|全部理解|部分理解|需要重新讲解"
    for s in parse_task_summaries(ctx["sdir"]):
        m = re.search(rf"目标测评[^\u4e00-\u9fff]{{0,8}}?({EVAL_WORDS})", s["mastery"])
        if not m:
            continue
        stxt = _sum_txt(s)
        stns = _ns2(stxt)
        for k in progress["kps"]:
            ks = _ns2(k["name"])
            # 明细优先：档案「掌握情况」按知识点分列
            # （如「目标测评 部分达成（变量与数据类型 全部达成；条件判断 if 部分达成）」）
            km = re.search(rf"{re.escape(k['name'])}[^\u4e00-\u9fff]{{0,12}}?({EVAL_WORDS})", s["mastery"])
            if km:
                detail_map[k["name"]] = km.group(1)   # 明细：最近一条明细覆盖（archives 升序）
            elif k["name"] in detail_map:
                continue                              # 已有明细 → 不被统一值回退覆盖
            elif ks and ks in stns:
                eval_map[k["name"]] = m.group(1)      # 完整命中（最近一条覆盖）
            elif ks and k["name"] not in eval_map and not _is_unit_arch2(s) and kp_match(k["name"], stxt):
                eval_map[k["name"]] = m.group(1)      # 词根兜底（首个，防污染后续覆盖）
    eval_map.update(detail_map)                       # 明细最终覆盖回退值
    # v1.5.43：测评台账为「目标达成度」的权威源——台账有该知识点行则覆盖档案散文解析值
    # （文件不存在/无该行 → 静默沿用上面的档案解析，存量课程行为不变）
    _led = ledger_load(ctx["sdir"])
    for k in progress["kps"]:
        k["eval"] = _led["eval"].get(k["name"]) or eval_map.get(k["name"], "")

    now = datetime.now()
    merged_contents = merge_unit_contents(task_contents, unit)
    return {
        "student_name": ctx["student_name"], "student_id": ctx["sid"],
        "course_name": ctx["course_name"], "route": "tasklist",  # 学习任务工作台=备课包学习（方式1），按备课包学习路径
        "updated": now.strftime("%Y-%m-%d %H:%M"),
        "task_id": t["id"], "task_name": t["name"], "weeks": t["weeks"], "spec": t["spec"],
        "spec_ok": progress["spec_ok"],          # v1.5.43：任务页「是否已备课」的唯一判据
        "carrier_ok": progress["carrier_ok"],    # v1.5.47：任务页「教师载体是否已就位」的唯一判据
        "done": progress["done"], "total": progress["total"], "percent": progress["percent"],
        "status": progress["status"],
        "kps": progress["kps"],
        "fragments": task_fragments,
        "reports": task_reports,
        "contents": merged_contents,
        "sessions": sessions,
        "home": "learning-workspace.html",
        # v1.5.18：待巩固清单（派生重算，仅本任务知识点）· 过期材料计数
        "pending": pending_consolidation(t["kps"], quizzes, ctx["topics_map"], ctx["spec_meta"], ctx["feyn"], ctx["sdir"]),
        "stale_count": len(stale_materials(ctx["sdir"], ctx["kb_fp"])),   # v1.5.20：全量
    }

# ---------- 主流程 ----------

def main():
    if len(sys.argv) < 3:
        print("用法: generate_workspace.py <课程目录> <学号> [--session <会话文件名> | --task <任务ID|all>]")
        sys.exit(1)
    course_dir, sid = sys.argv[1], sys.argv[2]
    ctx = load_context(course_dir, sid)
    sdir = ctx["sdir"]
    warn_misplaced_html(sdir)  # 材料误落子目录（知识点名未安全化）预警

    if "--task" in sys.argv:
        i = sys.argv.index("--task")
        if i + 1 >= len(sys.argv):
            print("❌ --task 需要学习任务 ID 参数（如 LT1；或 all 刷新全部任务详情）")
            sys.exit(1)
        task_id = sys.argv[i + 1]
        if task_id == "all":
            tasks = parse_learning_tasks(course_dir)
            if not tasks:
                print("ℹ️ 无学习任务清单（tasks/learning-tasks.md），跳过任务详情刷新")
                sys.exit(0)
            ok_n = 0
            for t in tasks:
                try:
                    data = build_task(ctx, t["id"])
                    out = os.path.join(sdir, f"{t['id']}.html")
                    render(out, data, "task-detail.html")
                    ok_n += 1
                except Exception as e:  # 单任务异常隔离，不中断其余任务
                    print(f"⚠️ 任务 {t['id']}（{t['name']}）生成失败已跳过: {e}")
            print(f"✅ 学习任务详情已刷新: {ok_n}/{len(tasks)} 个任务")
            sys.exit(0)
        data = build_task(ctx, task_id)
        out = os.path.join(sdir, f"{task_id}.html")
        render(out, data, "task-detail.html")
        print(f"✅ 学习任务详情已生成: {out}")
        print(f"   任务: {data['task_name']}（{data['weeks']}）| 进度: {data['done']}/{data['total']} ({data['percent']}%) | 会话: {len(data['sessions'])}")
    elif "--session" in sys.argv:
        i = sys.argv.index("--session")
        if i + 1 >= len(sys.argv):
            print("❌ --session 需要会话文件名参数")
            sys.exit(1)
        session_file = sys.argv[i + 1]
        data = build_session(ctx, session_file)
        out = os.path.join(sdir, session_file[:-3] + ".html")
        render(out, data, "session-workspace.html")
        print(f"✅ 会话工作台已生成: {out}")
        print(f"   会话: {data['session_type']} · {data['topic']} | 任务进度: {data['done']}/{data['total']} ({data['percent']}%)")
    else:
        data = build_course(ctx)
        out = os.path.join(sdir, "learning-workspace.html")
        render(out, data, "learning-workspace.html")
        if data.get("mode") == "task":
            # 课程框架（学习任务主轴）生成后自动带出全部任务详情（任务卡链接可达）
            lt_list = parse_learning_tasks(course_dir)
            ok_n = 0
            for t in lt_list:
                try:
                    d2 = build_task(ctx, t["id"])
                    render(os.path.join(sdir, f"{t['id']}.html"), d2, "task-detail.html")
                    ok_n += 1
                except Exception as e:  # 单任务异常隔离，不中断其余任务
                    print(f"⚠️ 任务 {t['id']}（{t['name']}）生成失败已跳过: {e}")
            if ok_n != len(lt_list):
                print(f"⚠️ 学习任务详情带出 {ok_n}/{len(lt_list)} 个（个别失败跳过，总览仍可打开）")
        print(f"✅ 学习工作台（课程总览）已生成: {out}")
        if data.get("mode") == "task":
            print(f"   课程: {data['course_name']} | 学习任务: {data['done_tasks']}/{data['total_tasks']} | 掌握度: {len(data['mastery_grid'])} 知识点 | 报告: {len(data['reports'])}")
        else:
            print(f"   课程: {data['course_name']} | 会话: {data['done_sessions']}/{data['total_sessions']} | 掌握度: {len(data['mastery_grid'])} 知识点 | 报告: {len(data['reports'])}")

if __name__ == "__main__":
    main()