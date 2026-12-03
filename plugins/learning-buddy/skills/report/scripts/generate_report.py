#!/usr/bin/env python3
"""
学习报告生成器（tasklist 路线版）
输入: 课程目录 + 学号 + 报告类型 (task|unit|self|review) [任务名/备课主题]
输出: course/<course_id>/students/<学号>/reports/<报告名>.md （五段结构，沿用 evaluation-schema）

报告类型按学习方式区分：
  - task  = 任务级报告（方式1 单个 tasklist 任务完成）
  - unit  = 学习单元级报告（方式1 学习单元[备课包]全部任务完成）
  - self  = 自由学习报告（方式2）
  - review= 复习学习报告（方式5）

数据源（tasklist 路线）:
  - course/<course_id>/students/<学号>/learning-log.md
      任务完成行「任务[备课主题] N/M 完成 - 任务名」+ 测验行「测验N 范围:知识点名或学习单元名 正确率:XX% 错误类型:XX」
  - course/<course_id>/specs/<备课主题>.md  备课包「学习范围与目标」表（知识点列表；同时用于单元级测验范围名「学习单元名」→ 知识点映射）
  - course/<course_id>/students/<学号>/sessions/   学习会话记录（self/review）
  - kb/concept-map.md           概念依赖网络（下一步推荐顺序）
  - kb/knowledge-base.md        知识点权威边界（防幻觉）
  - ~/.workbuddy/student-profile.md    学生身份（**只读取姓名**；学号仅用于与入参比对、不一致时告警，专业不读取）
  - course/<course_id>/students/<学号>/profile.md  本课程学习偏好
"""
import os, re, json, sys, glob, hashlib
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


# v1.5.41（F11）：文件名安全化（与 generate_workspace.py.safe_name **同一替换口径**、单一事实源
# 见 course-schema「文件命名安全化规则」）——知识点名/任务名/学习单元名进入文件名前，
# 把 `\ / : * ? " < > |`、控制字符替换为 `-`，去首尾空格与末尾点。只替换非法字符、**不缩略语义**。
UNSAFE_NAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe_name(name):
    """文件名安全化：非法字符 → `-`、去首尾空格与末尾点；空则「未命名」（不缩略语义）"""
    return UNSAFE_NAME_RE.sub("-", (name or "").strip().rstrip(".")) or "未命名"


# v1.5.20：行首标记识别（碎片式行 / 会话类型行的**统一判据**，两脚本逐字一致、勿单改一侧）
# 动因：原报告侧用 `line.startswith("[待复核]")` 判定前缀，而日志行实际写作「时间戳在前」
# （`[2026-09-26 20:12] [待复核] …`）→ 前缀排除**静默失效**（该行混入报告统计）；
# 工作台侧则用宽松的 `in` 判定。现统一为「取行首方括号标记序列、与标记表求交」，
# 时间戳与标记的先后顺序均不受影响。
# v1.5.21：**先剥离行首的列表符与「裸时间戳」**再取标记序列——course-schema 的硬格式是
# `[YYYY-MM-DD HH:MM] [标记]`，但历史/手写日志存在两种写法：`2026-09-26 20:12 [专项] …`
# （时间戳无方括号）与 `- [专项] …`（Markdown 列表符）。二者都会让 v1.5.20 的判据整条失效
# → 碎片式行重新混入统计与掌握度。剥离**仅限行首**，正文中的方括号不受影响。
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


def is_quiz_line(line):
    """严格判定测验记录行：须含「正确率」或「测验N 范围:」模式，排除任务名含"测验"的完成行。
    v1.5.19：**排除「测验修正」行**——它修正既有证据，不计为一次新测验。"""
    if "测验修正" in line:
        return False
    # v1.5.20：碎片式行（[专项] 测验 … 正确率:XX%）**一律不计为测验**——即使上游过滤漏排（防御性）
    if is_fragment_line(line):
        return False
    if "正确率" in line:
        return True
    return bool(re.search(r"测验\s*\d+\s*范围", line))

def activity_of(line):
    """行 → 活动名（判据集合与 elif 顺序即优先级，与 v1.5.19 起的既有口径完全一致）。判不出 → None

    v1.5.40：由 `parse_log` 的 elif 链提取为独立函数——去重需**两遍**扫描（第一遍先收「专用活动行」）。
    注：`generate_workspace.py` **无**对应实现（工作台不做活动计数），此处不适用「两脚本成对」；
    但 `activity_flags` 的关键词判据须与本函数保持一致（勿单改一侧的关键词表）。"""
    if "探索" in line or "场景" in line: return "探索"
    if "讲解" in line: return "讲解"
    if "费曼" in line or "复述" in line: return "费曼"
    if "练习" in line: return "练习"
    if "讨论" in line: return "讨论"
    if "反思" in line: return "反思"
    return None


def parse_log(log_md):
    """learning-log → (各活动完成次数, 测验明细)

    v1.5.40（真实演练实测 F5）：**任务进度行不与活动行重复计入活动统计**。阶段 2 的同一事件在日志里
    有两行——`任务[循环结构] 2/4 完成 - 费曼复述`（进度行）与 `费曼复述 循环 for/while 结果:…`
    （活动行）；原实现把两行**分别**归类 → 费曼/讨论各被记 2 次（既有 LT1 报告同样复现，属长期缺陷）。
    去重口径：**活动行优先**——某活动只要在本次统计范围内出现**专用活动行**，任务进度行即不再为其计数；
    反之（lesson 的「讲解/探索/练习/反思」只有任务行这一条记录）仍由任务行计入。**不得一律排除任务行**
    ——实测真实日志里 LT1 的「讲解」「费曼」就只存在于任务行，一律排除会把计数打成 0。
    口径单一事实源见 course-schema「行文措辞约束（关键词分类防误判）」条。"""
    lines = log_md.splitlines()
    # 专用活动行 → 归属备课主题：取「最近一个前置任务进度行」的主题。阶段 2 的活动行与任务完成行由同一
    # 事件写出（紧随其后、常为同一时间戳），故归属可靠；无前置任务行的活动行归 None，**不参与去重**
    # ——宁可不去重，也不能因跨单元误判而少计（实测：跨单元日志里 LT1 的「讲解/费曼」只有任务行这一条记录）。
    # 另：`[self]`/`[review]` 标记行属**另一会话**，一律不入池——否则「lesson 任务行的讲解」会被
    # 「自学会话的讲解行」误判为同一事件而删掉（L2 夹具实测踩到：混合日志下讲解应由 2 变 1）。
    dedicated, _cur = {}, None
    for _l in lines:
        _tm = TASK_DONE_RE.search(_l)
        if _tm:
            _cur = _tm.group(1).strip()
            continue
        if is_session_mark_line(_l):
            continue        # v1.5.40：[self]/[review] 行属**另一会话**，与 lesson 任务行不可能是同一事件
        _a = activity_of(_l)
        if _a:
            dedicated.setdefault(_cur, set()).add(_a)
    quizzes = []
    fixes = {}      # v1.5.19：测验修正行 → {测验序号: 修正后正确率}
    activities = {"讲解": 0, "探索": 0, "费曼": 0, "练习": 0, "讨论": 0, "反思": 0, "测验": 0}
    for line in lines:
        if "测验修正" in line:
            m_n = re.search(r"测验修正\s*测验?\s*(\d+)", line)
            m_r = re.search(r"正确率[:：]\s*(\d+)%", line)
            if m_n and m_r:
                fixes[m_n.group(1)] = m_r.group(1) + "%"
            continue
        if is_quiz_line(line):
            activities["测验"] += 1
            m = re.search(r"(\d+)%", line)
            rng_m = re.search(r"范围[^：:]*[：:]\s*(.+?)(?:\s+正确率|$)", line)
            n_m = re.search(r"测验\s*(\d+)", line)
            quizzes.append({"line": line.strip()[:70], "rate": m.group(1)+"%" if m else "—",
                            "range": rng_m.group(1) if rng_m else "",
                            "seq": n_m.group(1) if n_m else ""})
        else:
            tm = TASK_DONE_RE.search(line)
            a = activity_of(line)
            # 任务进度行：仅当**同一备课主题**已有该活动的专用活动行时才跳过（活动行优先，同一事件不数两次）
            if a and not (tm and a in dedicated.get(tm.group(1).strip(), ())):
                activities[a] += 1
    for q in quizzes:      # v1.5.19：应用修正（覆盖同序号正确率，与工作台同口径）
        if q.get("seq") and q["seq"] in fixes:
            q["rate"] = fixes[q["seq"]]
    return activities, quizzes

def count_pending_review(log_md):
    """[待复核] 行 → 待复核项数（v1.5.19：审校出口的上报通道；不入统计，仅提示教师复核）

    v1.5.21：判据统一走 `is_fragment_line`（原为 `in` 子串判定 → 与工作台不同源）"""
    return sum(1 for l in (log_md or "").splitlines() if "待复核" in line_marks(l))

def overall_rate_of(quizzes):
    """综合正确率（v1.5.21 · 与掌握度**同源**）→ (正确率文本, (证据条数, 加权值|None))

    同取「最近 ≤5 条证据的归一化递增加权正确率」。原取**最后一次**（`rates[-1]`）→ 同一份报告里
    「综合正确率 50%」与「掌握度 51%（加权）」两个数字并存、口径不同且无从解释，教师会以为是统计错误。"""
    hits = [int(q["rate"].rstrip("%")) for q in quizzes if q["rate"] != "—"]
    w = weighted_rate(hits) if hits else None
    return (f"{round(w)}%" if w is not None else "尚未测验"), (hits, w)


def grade(rate):
    r = int(rate.rstrip("%")) if rate and rate.endswith("%") else 0
    if r >= 80: return "优秀"
    if r >= 60: return "良好"
    if r >= 40: return "需巩固"
    return "未掌握"

def kp_match(rng, kp):
    """知识点匹配：范围名与知识点名模糊匹配（包含或公共词根）"""
    if not rng or not kp:
        return False
    if rng in kp or kp in rng:
        return True
    return any(rng[i:i+2] in kp for i in range(len(rng)-1))

def range_hits_kp(rng, kp, topics=None):
    """测验范围名是否命中知识点：范围可能是学习单元名（覆盖该单元全部知识点，需经 topics 映射）或知识点名。
    知识点名匹配用「包含关系」（互为子串），不用 2-gram 词根——避免「线性查找 / 二分查找」等共享词根的知识点互相误伤。"""
    if not rng or not kp:
        return False
    if topics and rng in topics:
        return kp in topics[rng]
    return rng in kp or kp in rng

# ---------- tasklist 任务解析 ----------

TASK_DONE_RE = re.compile(r"任务\[([^\]]*)\]\s*(\d+)/(\d+)\s*完成\s*-\s*(.+)")

def parse_done_tasks(log_md):
    """解析 learning-log 任务完成行「任务[备课主题] N/M 完成 - 任务名」
    → [{topic, n, m, name}]（按日志顺序，即完成时间序）"""
    tasks = []
    for line in log_md.splitlines():
        m = TASK_DONE_RE.search(line)
        if m:
            tasks.append({"topic": m.group(1).strip(),
                          "n": int(m.group(2)), "m": int(m.group(3)),
                          "name": m.group(4).strip()})
    return tasks

# ── 备课包范围表「节起始」判据（v1.5.40 加固；与 generate_workspace.py 逐字一致，两脚本成对，勿单改一处）──
# 动因（真实演练实测 F1）：原判据为「行内含该模块名」——**正文任何位置提及都算节起始**。备课包母版
# （course-init/templates/lesson-spec.md.template）第 7 行的说明段为讲清「不得出现另一个禁词」的约束，
# 写到了本模块名 → 说明段先命中节起始，真模块标题随即被 `s.startswith("## ")` 判成**终止符**
# → 知识点列表恒为空（报告报「未找到学习范围」、工作台知识点数为 0，两者都不指向真实原因）。
# 加固：节起始必须是**标题行**（`##`~`####`）且含模块名；正文提及一律不生效。
# **失效回落**：整份 spec 找不到标题形态的模块头时（教师写成非标准标题），回落旧判据并告警——
# 宁可保留「旧行为可用」，也不要让加固把本来能解析的备课包变成解析不了（fail-open，不静默）。
SCOPE_HEADING_RE = re.compile(r"^#{2,4}\s+.*学习范围与目标")

def scope_start_gate(spec):
    """→ (判定函数, 是否回落旧判据)。与 generate_workspace.py 逐字一致，勿单改一处。"""
    if any(SCOPE_HEADING_RE.match(l.strip()) for l in spec.splitlines()):
        return (lambda line: bool(SCOPE_HEADING_RE.match((line or "").strip()))), False
    return (lambda line: "学习范围与目标" in (line or "")), True

def parse_spec_kps(course_dir, topic):
    """读备课包 specs/<topic>.md 的「学习范围与目标」表 → 知识点列表（按列名映射，兼容列顺序与「知识点/知识点描述」列名）"""
    topic = norm_spec_value(topic)          # v1.5.43（F14）：入口统一归一化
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
        # 解析一路吃到「权威学习材料与融入规则」表（其「关联知识点」「类型」列与范围表同名不同义），
        # 表现为知识点重复 + 类型取到材料类型（text/image）→ 掌握门静默错判、且不报错。
        # 与 generate_workspace.py 逐字一致（两脚本成对，勿单改一处）
        if in_scope and (s.startswith("---") or s.startswith("## ")):
            break
        if gate(line):                       # v1.5.40：节起始必须是标题行（正文提及不再劫持）
            in_scope = True
            continue
        if not (in_scope and line.startswith("|")):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if any("知识点" in c for c in cells) and any(c in ("序号", "#", "编号", "No.", "No") for c in cells):  # 表头行 → 记录知识点列索引
            # v1.5.21：取**首个**含「知识点」的列——与 generate_workspace.py 同规则。
            # 历史上此处 `for` 循环取**末个**，两脚本知识点名完全不同（掌握度归因/材料归并全错位）。
            kp_i = next((j for j, c in enumerate(cells) if "知识点" in c), None)
            continue
        if kp_i is not None and cells and cells[0].isdigit():
            if kp_i < len(cells) and cells[kp_i].strip():
                kps.append(cells[kp_i].strip())
    return kps

def parse_spec_topics(course_dir):
    """扫描 specs/*.md → {备课主题: 知识点列表}，用于单元级测验范围名（学习单元名）→ 知识点映射"""
    topics = {}
    sdir = os.path.join(course_dir, "specs")
    for f in sorted(glob.glob(os.path.join(sdir, "*.md"))):
        topic = os.path.splitext(os.path.basename(f))[0]
        kps = parse_spec_kps(course_dir, topic)
        if kps:
            topics[topic] = kps
    return topics

# 阶段2 单元级任务的知识点列固定信号值（v1.5.21：与 generate_workspace.py 同名同义，**不是知识点名**）
UNIT_ALL_MARK = "覆盖全部知识点"


def is_stage2_task(name):
    """阶段2 单元级任务（费曼复述/问题讨论/测验，覆盖本学习单元全部知识点）"""
    return any(k in name for k in ("费曼", "复述", "讨论", "测验"))

def is_unit_stage1_task(name):
    """整体学习阶段1 任务（整体讲解 + 整体目标测评，覆盖本学习单元全部知识点 · v1.5.9）"""
    return "整体" in name and ("讲解" in name or "目标测评" in name)

def extract_core(task_name):
    """从任务名提取核心知识点（去活动词），用于备课包缺失时的回退"""
    core = task_name
    for w in ["费曼复述", "问题讨论", "引导练习", "反思总结", "讲解", "练习", "测验", "复述", "讨论", "反思"]:
        core = core.replace(w, "")
    return core.strip()

def task_kps(task_name, spec_kps):
    """任务 → 知识点列表：
    - 阶段2 任务（费曼/讨论/测验）→ 备课包全部知识点（覆盖全部）
    - 阶段1 任务（讲解 X）→ 任务名匹配到的知识点（单知识点）
    - 备课包缺失 → 从任务名提取核心词回退
    """
    if is_stage2_task(task_name) or is_unit_stage1_task(task_name):
        if spec_kps:
            return spec_kps
        core = extract_core(task_name)
        return [core] if core else [task_name]
    matched = [kp for kp in spec_kps if kp in task_name or task_name in kp or kp_match(kp, task_name)]
    if matched:
        return matched
    core = extract_core(task_name)
    if core:
        return [core]
    return spec_kps or [task_name]

def find_task(done_tasks, arg4, course_dir):
    """任务级报告：按任务名/知识点匹配任务完成行；不传则取最近完成"""
    if not arg4:
        return done_tasks[-1] if done_tasks else None
    for t in done_tasks:
        if arg4 in t["name"]:
            return t
    for t in done_tasks:
        spec_kps = parse_spec_kps(course_dir, t["topic"])
        tkps = task_kps(t["name"], spec_kps)
        if any(kp_match(arg4, kp) for kp in tkps):
            return t
    return None

def check_unit_done(done_tasks, topic):
    """学习单元完成判定：该备课主题所有任务 N 覆盖 1..M（基于学生个人进度）"""
    unit = [t for t in done_tasks if t["topic"] == topic]
    if not unit:
        return f"❌ 学习单元「{topic}」尚无任务完成记录，请先完成学习"
    m = max(t["m"] for t in unit)
    done_n = {t["n"] for t in unit}
    missing = [i for i in range(1, m + 1) if i not in done_n]
    if missing:
        return f"❌ 学习单元「{topic}」尚未完成（未完成任务序号：{missing}），完成后再生成学习单元级报告"
    return None

# ---------- 行级知识点匹配 ----------

def line_has_kp(line, kp, topics=None):
    """日志行级知识点匹配：知识点名直接包含于行、行内「范围:」字段匹配（范围可能是学习单元名）。
    不做整行词根扫描（避免「错误类型」中的「类型」误伤知识点「数据类型」）"""
    if not kp or not line:
        return False
    if kp in line:
        return True
    m = re.search(r"范围[^：:]*[：:]\s*(.+?)(?:\s+正确率|$)", line)
    if m and range_hits_kp(m.group(1), kp, topics):
        return True
    return False

def filter_log_by_type(log_md, session_type, kps=None, topic=None, topics=None):
    """按会话类型 + 知识点过滤 learning-log：
    - self/review：保留类型标记行，且与目标会话知识点匹配
    - lesson：排除 self/review 标记行与碎片式 [专项]/[答疑]/[载体自查] 行（[载体自查] 为 v1.5.16 前历史数据，仍兼容跳过）；任务完成行按备课主题隔离（阶段2 覆盖本单元全部
      知识点、阶段1 按知识点匹配），非任务行（测验/讲解/讨论记录）按知识点匹配
    """
    if session_type in ("self", "review"):
        lines = [l for l in log_md.splitlines() if session_type in line_marks(l)]   # v1.5.20：统一判据
        if kps:
            lines = [l for l in lines if any(line_has_kp(l, kp, topics) for kp in kps)]
        return "\n".join(lines)
    if session_type == "lesson" and kps:
        result = []
        for l in log_md.splitlines():
            # v1.5.20：统一判据（原 startswith 在「时间戳在前」的行上会静默失效）
            if is_session_mark_line(l) or is_fragment_line(l):
                continue
            tm = TASK_DONE_RE.search(l)
            if tm:
                # 任务完成行：属于目标备课主题才保留
                if topic and tm.group(1).strip() != topic:
                    continue
                name = tm.group(4).strip()
                if is_stage2_task(name) or any(line_has_kp(l, kp, topics) for kp in kps):
                    result.append(l)
                continue
            # 非任务行（测验/讲解/讨论记录）：按知识点匹配
            if any(line_has_kp(l, kp, topics) for kp in kps):
                result.append(l)
        return "\n".join(result)
    return log_md

# ---------- 知识点类型与掌握判定（v1.5.18 · 与 generate_workspace.py **成对维护**，勿单改一处） ----------

KP_TYPES = ("记忆", "步骤", "概念", "设计")
QUANT_TYPES = ("记忆", "步骤")
GATE_THRESHOLD = 60
RECENCY_WEIGHTS = (0.5, 0.7, 0.85, 0.95, 1.0)
MIN_EVIDENCE_FULL = 3

_TYPE_CUES = (
    ("设计", ("设计", "论证", "评价", "规划", "迁移")),
    ("概念", ("阐述", "说明", "描述", "区分", "概括", "举例", "解释", "辨析")),
    ("步骤", ("步骤", "推导", "计算", "实现", "编写", "调试", "运行", "运用", "声明")),
    ("记忆", ("列举", "说出", "复述", "识别", "记住")),
)

def parse_spec_kp_meta(course_dir, topic):
    """specs「学习范围与目标」表 → {知识点: {"type", "objective"}}"""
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
        # v1.5.24（J2）：节终止判据 = `---` **或下一个二级标题**——只认 `---` 时，教师漏写分隔线会让
        # 解析一路吃到「权威学习材料与融入规则」表（其「关联知识点」「类型」列与范围表同名不同义），
        # 表现为知识点重复 + 类型取到材料类型（text/image）→ 掌握门静默错判、且不报错。
        # 与 generate_workspace.py 逐字一致（两脚本成对，勿单改一处）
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
    """按「教学目标」行为动词推断类型；判不出 → 回退「概念」（定性门）"""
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
    return "定量" if kp_type in QUANT_TYPES else "定性"

def parse_feynman_results(log_md):
    """费曼复述结果行 → {知识点: [结果,…]}（无「结果:」字段的历史行视为未判定）

    v1.5.21：**碎片式行（[专项]/[答疑]/[载体自查]/[待复核]）一律不收**——方式 3/4 的碎片式费曼
    按 course-schema「不计入掌握度、不占进度」处理；与 generate_workspace.py 成对同判据。"""
    out = {}
    for line in (log_md or "").splitlines():
        if "费曼复述" not in line:
            continue
        if is_fragment_line(line):      # v1.5.21：碎片式费曼不作定性门证据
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
    """最近 ≤5 条证据的**归一化递增加权正确率**（%）；权重按旧→新取 RECENCY_WEIGHTS 前 len 项"""
    if not hits:
        return None
    recent = hits[-5:]
    ws = RECENCY_WEIGHTS[:len(recent)]
    return sum(w * r for w, r in zip(ws, recent)) / sum(ws)

def kp_hits_r(kp, quizzes, topics=None):
    """该知识点的测验证据（正确率 int 列表，按时间序）"""
    return [int(q["rate"].rstrip("%")) for q in quizzes
            if range_hits_kp(q.get("range"), kp, topics) and q["rate"] != "—"]

def feyn_hits(kp, feyn):
    """知识点 → 费曼结果列表（精确键优先，其次模糊匹配）

    v1.5.21：费曼行知识点名经文件名安全化后与 specs 原知识点名**逐字不同**（`循环 for/while`
    → `循环 for-while`）→ 精确取键取不到 → 定性证据静默丢失。与 generate_workspace.py 成对同义。"""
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

def kp_mastery_r(kp, quizzes, topics=None, spec_meta=None, feyn_map=None, arch_map=None, disc_map=None):
    """知识点掌握状态（口径同 generate_workspace.py.kp_mastery）"""
    ty = kp_type_of(kp, spec_meta)
    gate = gate_of(ty)
    base = {"type": ty, "gate": gate, "n": 0, "w": None, "rate": "—", "note": ""}
    if gate == "定性":
        arch = (arch_map or {}).get(kp, "")
        res = feyn_hits(kp, feyn_map)
        dres = (disc_map or {}).get(kp, "")        # v1.5.43：问题讨论三维评价为定性门证据之一
        if any(r in ("深刻理解", "基本正确") for r in res):
            return dict(base, status="已掌握", rate="定性通过", n=1, note="费曼复述通过（解释性证据）")
        if arch in LEDGER_EVAL_PASS:
            return dict(base, status="已掌握", rate="定性通过", n=1, note="目标测评全部达成")
        if dres in LEDGER_DISC_PASS:
            return dict(base, status="已掌握", rate="定性通过", n=1, note="问题讨论达标（三维评价证据）")
        if res or arch or dres:
            # v1.5.43：失败原因**按实际未通过的证据逐项列出**（与工作台同口径）
            _fails = []
            if res:
                _fails.append("费曼复述未通过")
            if arch:
                _fails.append(f"目标测评{arch}")
            if dres:
                _fails.append(f"问题讨论{dres}")
            return dict(base, status="学习中", rate="定性未通过",
                        note="定性证据未通过（" + "；".join(_fails)
                             + "）——建议用自己的话讲清并复核讨论薄弱环节")
        # v1.5.18：无定性证据 → 回退定量门（与工作台同口径）
        hits = kp_hits_r(kp, quizzes, topics)
        if hits:
            w, n = weighted_rate(hits), len(hits)
            rate = f"{round(w)}%"
            status = ("已掌握" if (w >= GATE_THRESHOLD and n >= MIN_EVIDENCE_FULL)
                      else ("初步达成" if w >= GATE_THRESHOLD else "学习中"))
            return dict(base, status=status, rate=rate, n=n, w=w,
                        note=f"定量回退（{n} 次证据 · 加权 {round(w)}%）——建议用费曼复述复核")
        return dict(base, status="未开始")
    hits = kp_hits_r(kp, quizzes, topics)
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

def pending_consolidation(kps, quizzes, topics=None, spec_meta=None, feyn_map=None, arch_map=None, disc_map=None):
    """待巩固清单（**派生重算**）：当前加权 <60% 或证据不足；后续证据达标即自动移出"""
    out = []
    for kp in kps:
        info = kp_mastery_r(kp, quizzes, topics, spec_meta, feyn_map, arch_map, disc_map)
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
    """学生根目录材料 HTML 中**知识库指纹不一致**的文件名列表（v1.5.18）"""
    out = []
    if not kb_fp or not os.path.isdir(sdir):
        return out
    for f in sorted(os.listdir(sdir)):
        if not f.endswith(".html") or f == "learning-workspace.html":
            continue
        if re.match(r"LT\d+\.html$", f) or re.match(r"(lesson|self|review)-.+\.html$", f):
            continue
        try:
            head = read(os.path.join(sdir, f))[:4000]
        except OSError:
            continue
        m = re.search(r'<meta\s+name="kb-fingerprint"\s+content="([^"]+)"', head)
        if m and m.group(1).strip() != kb_fp:
            out.append(f)
    return out

def compute_mastery_kps(kps, quizzes, topics=None, spec_meta=None, feyn_map=None, arch_map=None, disc_map=None):
    """掌握度矩阵（v1.5.18）：按知识点**类型**分流——定量门取**归一化递增加权正确率**，
    定性门取目标测评达成 / 费曼复述；返回 (知识点, 正确率显示, 评级)（与工作台同口径）"""
    rows = []
    for kp in kps:
        info = kp_mastery_r(kp, quizzes, topics, spec_meta, feyn_map, arch_map, disc_map)
        r = info["rate"]
        g = grade(r) if r.endswith("%") else ("⏳" if r == "—" else r)
        rows.append((kp, r, g))
    return rows

def activity_flags(kp, log_md, topics=None):
    """每知识点活动完成情况：按行内容是否含该知识点（阶段2 任务覆盖全部知识点）+ 活动关键词判定

    v1.5.40 备注（**勿据此「顺手统一」**）：本函数**必须**保留「任务进度行也参与判标记」——阶段 2 任务
    覆盖全部知识点，其完成行正是「该知识点也做了这项活动」的**唯一**依据；若照 `parse_log` 的去重口径
    把任务行排除，阶段 2 的活动标记会**集体消失**（标记是布尔值，本就不存在重复计数问题）。"""
    flags = {"讲解": "—", "探索": "—", "费曼": "—", "练习": "—", "讨论": "—", "反思": "—"}
    for line in log_md.splitlines():
        tm = TASK_DONE_RE.search(line)
        stage2 = tm and is_stage2_task(tm.group(4).strip())
        if not stage2 and not line_has_kp(line, kp, topics):
            continue
        if "探索" in line or "场景" in line: flags["探索"] = "✓"
        if "讲解" in line: flags["讲解"] = "✓"
        if "费曼" in line or "复述" in line: flags["费曼"] = "✓"
        if "练习" in line: flags["练习"] = "✓"
        if "讨论" in line: flags["讨论"] = "✓"
        if "反思" in line: flags["反思"] = "✓"
    return flags

def kp_err_type(kp, log_md, topics=None):
    """该知识点最近一次测验的错误类型（按匹配行取最新）"""
    for line in reversed(log_md.splitlines()):
        if not line_has_kp(line, kp, topics):
            continue
        m = re.search(r"错误类型[:：](\S+)", line)
        if m:
            return m.group(1)
    return "—"

def parse_concept_order(course_dir):
    """从概念图解析推荐学习顺序（如：变量→条件→循环）→ [知识点列表]

    v1.5.74：改为**行首锚定 + 仅认排序行**——原正则 `推荐顺序[^：:]*[：:]` 的 `[^：:]` 可跨行，
    文件其他地方（注释、统计行）只要出现「推荐顺序」四字就会把后续任意一节的内容抓成顺序
    （实测抓到过「节点：5 个 ｜ 依赖边：4 条」）。`re.M` + `^` 锚定后只认本节那一行。
    """
    cm = read(os.path.join(course_dir, "kb", "concept-map.md"), "")
    m = re.search(r"^\s*[-*]?\s*\*{0,2}推荐顺序\*{0,2}\s*[：:]\s*(.+)$", cm, re.M)
    if not m:
        return []
    return [x.strip() for x in re.split(r"[→>、,，]", m.group(1)) if x.strip()]

def kp_stage_status(kp, log_md, quizzes, topics=None):
    """知识点三阶段学习闭环：理解(讲解/探索/费曼) → 应用(练习/讨论) → 检验(测验)"""
    flags = activity_flags(kp, log_md, topics)
    qs = [q for q in quizzes if range_hits_kp(q.get("range"), kp, topics) and q["rate"] != "—"]
    understand = flags["讲解"] == "✓" or flags["探索"] == "✓" or flags["费曼"] == "✓"
    apply_ = flags["练习"] == "✓" or flags["讨论"] == "✓"
    verify = len(qs) > 0
    return {"understand": understand, "apply": apply_, "verify": verify,
            "done": int(understand) + int(apply_) + int(verify), "quiz_count": len(qs)}

def kp_quiz_detail(kp, quizzes, log_md, topics=None):
    """知识点测验深度：次数 / 首次 / 最近 / 趋势 / 错误类型 / 掌握度"""
    qs = [q for q in quizzes if range_hits_kp(q.get("range"), kp, topics) and q["rate"] != "—"]
    if not qs:
        return {"count": 0, "first": "—", "last": "—", "trend": "尚未测验",
                "err": kp_err_type(kp, log_md, topics), "grade": "尚未测验"}
    first, last = qs[0]["rate"], qs[-1]["rate"]
    f, l = int(first.rstrip("%")), int(last.rstrip("%"))
    trend = "首次" if len(qs) < 2 else ("进步 ↑" if l > f else ("退步 ↓" if l < f else "稳定 →"))
    return {"count": len(qs), "first": first, "last": last, "trend": trend,
            "err": kp_err_type(kp, log_md, topics), "grade": grade(last)}

def kp_eval_text(q, s):
    """知识点学习效果评价：掌握度 + 闭环完整度 + 错误类型 → 一句话评价"""
    if q["grade"] in ("优秀", "良好"):
        if s["done"] == 3:
            return "掌握达标且闭环完整，建议保持并拓展专业场景应用"
        miss = [n for n, b in (("理解", s["understand"]), ("应用", s["apply"]), ("检验", s["verify"])) if not b]
        return "掌握达标，建议补全学习闭环（缺" + "、".join(miss) + "环节）"
    if q["grade"] in ("需巩固", "未掌握"):
        err = q["err"] if q["err"] not in ("—", "无") else "概念/逻辑"
        return "掌握未达标（主要错误：" + err + "），建议针对性巩固后重新测验"
    return "尚未测验，建议完成理解与应用后及时检验"

def recommend_next(order, all_quizzes, topics=None, spec_meta=None, feyn_map=None, arch_map=None, disc_map=None):
    """精准推荐：基于全量掌握状态 + 概念图依赖顺序（拓扑序，前置在前）

    v1.5.41（F8）：**与掌握表同源**——状态一律经 `kp_mastery_r` 取（掌握判定的单一事实源），
    因此费曼复述 / 目标测评等**定性证据**同样参与推荐。修复前本函数只按测验行判定，
    概念型知识点经定性门判「已掌握」后仍会被推荐「建议学习」，与同报告掌握表自相矛盾。

    - 第一个「学习中」（含定性未通过）→ 建议巩固（优先，它是后续知识的前置）
    - 否则第一个「未开始」→ 建议学习（前置已达成）
    - 全部已达成 → 完成；仅有「初步达成」→ 提示补足证据

    **契约**：推荐所点名的知识点一律不是「已掌握 / 初步达成」（回归有对拍断言守此条）。
    """
    if not order:
        return None
    status = {}
    for kp in order:
        m = kp_mastery_r(kp, all_quizzes, topics, spec_meta, feyn_map, arch_map, disc_map)
        status[kp] = (m["status"], m.get("rate") or "—")
    for kp in order:
        if status[kp][0] == "学习中":
            return f"知识点「{kp}」掌握度未达标（{status[kp][1]}），且是后续知识的前置，建议先巩固「{kp}」再继续"
    for kp in order:
        if status[kp][0] == "未开始":
            return f"建议学习「{kp}」（前置知识已达成，符合概念图依赖顺序）"
    weak = [kp for kp in order if status[kp][0] == "初步达成"]
    if weak:
        return "推荐路径已达成（其中「" + "」「".join(weak) + "」为初步达成、证据尚不充分），建议补充测验或费曼复述以确认掌握"
    return "本课程推荐路径已全部掌握，可进入下一学习单元或自由选择新知识点"

def _kb_split_cells(line):
    """表格行 → 单元格列表（知识库解析专用；与 learning-calendar.py / generate_workspace.py 逐字一致）。"""
    return [c.strip() for c in line.strip("|").split("|")]

def _kb_is_sep_row(cells):
    """Markdown 表分隔行判据：全部单元格为 `---` / `:--:` 形态。"""
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells)

def _kb_is_header_row(cells, nxt_line):
    """知识库表头判据（单一事实源 = course-schema「知识库列契约」）。

    必须同时满足：① 本行含「知识点」列名 ② 紧随下一行为分隔行。
    不得只判 `any("知识点" in c)`——「一句话说明」列含「知识点/视频」字样时，数据行会被
    误判为表头并整行跳过 → 视频链接静默丢失（报告「推荐视频」整段变空，不报错）。
    """
    if not any("知识点" in c for c in cells):
        return False
    return nxt_line is not None and _kb_is_sep_row(_kb_split_cells(nxt_line))

def parse_kb_videos(course_dir, kps):
    """从知识库读知识点视频链接，返回 {kp: url}（仅非占位，按列名映射「视频链接」列）"""
    kb = read(os.path.join(course_dir, "kb", "knowledge-base.md"), "")
    videos = {}
    kp_i = url_i = None
    lines = kb.splitlines()
    for idx, line in enumerate(lines):
        if not line.startswith("|"):
            continue
        cells = _kb_split_cells(line)
        if _kb_is_header_row(cells, lines[idx + 1] if idx + 1 < len(lines) else None):
            kp_i = next(j for j, c in enumerate(cells) if "知识点" in c)
            url_i = next((j for j, c in enumerate(cells) if "视频" in c), None)
            continue
        if kp_i is not None and url_i is not None and len(cells) > max(kp_i, url_i):
            kp, url = cells[kp_i], cells[url_i]
            if kp and not kp.startswith("-") and url and url not in ("—", "-", ""):
                videos[kp] = url
    return videos

# ---------- 任务级总结（archives：目标测评/讨论评价/存在问题/建议） ----------

# 单元级活动档案信号词：知识点匹配须排除（讨论/费曼/测验等档案不含知识点归因），
# 与 learning-platform 任务卡挂载逻辑保持一致
# v1.5.20：与 generate_workspace.py 的 UNIT_ARCHIVE_WORDS **逐字一致**（勿单改一侧）
_UNIT_WORDS = ("问题讨论", "讨论", "费曼", "复述", "测验", "单元", "评价")
_EVAL_RE = re.compile(r"目标测评[^\u4e00-\u9fff]{0,8}?(全部达成|部分达成|未达成|全部理解|部分理解|需要重新讲解)")
_EVAL_LEVELS = ("全部达成", "部分达成", "未达成", "全部理解", "部分理解", "需要重新讲解")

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


def parse_archives(sdir):
    """archives/*.md → [{task, fname, date, summary, mastery, problem, advice}]
    标题提取任务名 + 文件名基名（去日期）保留，作为知识点/任务匹配文本（与工作台同源）"""
    rows = []
    adir = os.path.join(sdir, "archives")
    if not os.path.isdir(adir):
        return rows
    for f in sorted(os.listdir(adir)):
        if not f.endswith(".md"):
            continue
        content = read(os.path.join(adir, f))
        if not content.strip():
            continue
        first = content.splitlines()[0] if content.splitlines() else ""
        # 从标题提取任务名：优先「任务总结 · <名>」，其次「任务 tX（<名>）」——
        # v1.5.21：补 `任务 tX（名）` 分支，与 generate_workspace.py.parse_task_summaries 同源
        # （此前报告缺该分支 → 同一档案两侧任务名不同：`问题讨论` vs `T-问题讨论`）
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
        # v1.5.21：档案只有「评价结论」（无「掌握情况」）时回退——与工作台 parse_task_summaries 同源
        if eval_txt and not mastery:
            m_rate = re.search(r"(\d+)%", eval_txt)
            mastery = ("测验 " + m_rate.group(1) + "%") if m_rate else ""
            m_kp = re.search(r"卡点=([^；;]+)", eval_txt)
            problem = m_kp.group(1).strip() if m_kp else problem
            m_adv = re.search(r"建议(.+)", eval_txt)
            advice = m_adv.group(1).strip() if m_adv else advice
        d = re.search(r"(\d{4}-\d{2}-\d{2})", f)
        rows.append({"task": task, "fname": re.sub(r"-\d{4}-\d{2}-\d{2}\.md$", "", f),
                     "date": d.group(1) if d else "—",
                     "summary": summary, "mastery": mastery,
                     "problem": problem, "advice": advice})
    return rows

def _ns(s):
    return re.sub(r"\s+", "", s or "")

def _arch_txt(x):
    return ((x.get("task") or "") + " " + (x.get("fname") or "")).strip()

def kp_archives(kp, rows):
    """知识点 → 该知识点相关档案（排除单元级活动档案，取日期最新）。
    匹配：完整去空格子串 > 词根（与工作台任务卡挂载同语义）"""
    ks = _ns(kp)
    cands = [x for x in rows if not any(w in _ns(_arch_txt(x)) for w in _UNIT_WORDS) and ks and ks in _ns(_arch_txt(x))]
    if not cands:
        cands = [x for x in rows if not any(w in _ns(_arch_txt(x)) for w in _UNIT_WORDS) and kp_match(kp, _arch_txt(x))]
    return max(cands, key=lambda x: x.get("date") or "") if cands else None

def arch_eval(row, kp=""):
    """档案「掌握情况」中的目标测评达成度（全部达成/部分达成/未达成），无则空。
    v1.5.9 整体学习：**先按知识点明细匹配**（如「变量与数据类型 全部达成」），命中用明细值，
    否则回退统一值——与工作台 generate_workspace.py 的归因口径保持一致。"""
    if not row:
        return ""
    txt = row.get("mastery") or ""
    if kp:
        km = re.search(rf"{re.escape(kp)}[^\u4e00-\u9fff]{{0,12}}?(" + "|".join(_EVAL_LEVELS) + ")", txt)
        if km:
            return km.group(1)
    m = _EVAL_RE.search(txt)
    return m.group(1) if m else ""

def act_archive(rows, scope_txt, words):
    """单元级活动档案（问题讨论/费曼复述等，按标题或文件名活动词），按范围取日期最新"""
    cand = [x for x in rows
            if any(w in _ns(_arch_txt(x)) or w in (x.get("task") or "") for w in words)]
    if not cand:
        return None
    st = _ns(scope_txt or "")
    hit = [x for x in cand if st and (st in _ns(_arch_txt(x)) or _ns(_arch_txt(x)) in st)]
    if not hit and scope_txt:
        hit = [x for x in cand if kp_match(scope_txt, _arch_txt(x))]
    return max((hit or cand), key=lambda x: x.get("date") or "")

def disc_archive(rows, scope_txt):
    """问题讨论档案（按范围匹配：lesson 备课主题 / self·review 会话知识点），取日期最新"""
    return act_archive(rows, scope_txt, ("问题讨论", "讨论"))

def feyn_archive(rows, scope_txt):
    """费曼复述档案（按范围匹配），取日期最新"""
    return act_archive(rows, scope_txt, ("费曼复述", "费曼", "复述"))

DATE_IN_NAME_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")

def date_first_key(path):
    """「取最新」的排序键（v1.5.12）：**文件名日期优先，mtime 仅作同日回退**。
    仅用 mtime 时，复制/解压/从备份恢复会重置时间戳 → 排序翻转 → 静默取到旧文件。
    与 generate_workspace.py 的同名函数保持同一口径（两脚本成对，勿单改一处）。"""
    m = DATE_IN_NAME_RE.search(os.path.basename(path))
    return (m.group(1) if m else "", os.path.getmtime(path))

def pref_row(section, label):
    """本课程偏好表按「行标签 + 反引号存储值」取值（v1.5.32）。

    **列序无关**（现行表：`| 字段 | 中文名 | 存储值 | 配置时间 |`）——旧实现按**固定列序**
    匹配（把存储值当作第 2 列），与实际表**恒不匹配** → 静默回退硬编码默认值
    （学生选的路线/风格与默认值不同时，报告显示错误值且不报错；v1.5.32 修）。
    返回 (存储值 ID, 中文名)；未命中返回 (None, None)。
    与 generate_workspace.py 的同名函数同一口径（两脚本成对，勿单改一处）。"""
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


# 任务链活动词（**长度降序**——复合词必须先于单词命中，否则切出「复述」这类伪知识点）
_CHAIN_ACTS = tuple(sorted(
    ("费曼复述", "问题讨论", "直接讲解", "针对性练习", "引导练习", "反思总结",
     "探索", "讲解", "费曼", "练习", "讨论", "测验", "反思"),
    key=lambda w: -len(w)))


def parse_session_kps(course_dir, sid, session_type):
    """从最近修改的会话文件提取知识点与状态（self/review 数据源）
    按「**文件名日期优先、mtime 同日回退**」排序（v1.5.12）——仅用 mtime 会因复制/解压/
    恢复备份重置时间戳而排序翻转、静默取到旧会话；同日多会话再由 mtime 决定先后
    返回 (知识点列表, 状态, 任务链原文)；无会话返回 ([], None, "")"""
    sdir = os.path.join(course_dir, "students", sid, "sessions")
    pat = os.path.join(sdir, f"{session_type}-*.md")
    files = sorted(glob.glob(pat), key=date_first_key, reverse=True)
    if not files:
        return [], None, ""
    c = read(files[0])
    status = "已完成" if ("**状态**：已完成" in c or "状态：已完成" in c) else ("进行中" if c else "未知")
    m = re.search(r"任务链[^：:]*[：:]\s*\[([^\]]+)\]", c)
    if not m:
        return [], status, ""
    kps = []
    for seg in re.split(r"[→,，]", m.group(1)):
        seg = seg.strip()
        # v1.5.21：活动词按**长度降序**匹配（复合词优先），否则「费曼复述（X）」会先命中「费曼」
        # 而切出伪知识点「复述」——该伪知识点随后被当作真实知识点参与掌握度归因，必然全部落空
        # 活动词与知识点之间**必须有分隔符**（冒号或空白）——否则「费曼复述」这类
        # 只有活动词、无知识点的段会回退匹配到「费曼」而切出伪知识点「复述」
        m2 = re.search(r"(" + "|".join(_CHAIN_ACTS) + r")(?:\s*[:：]\s*|\s+)([^（(]+)", seg)
        if not m2:
            continue
        # v1.5.21：整体学习会话链知识点写作 `A/B`，须**拆分**（否则合成一个不存在的知识点名）
        for part in re.split(r"[/、]", m2.group(2)):
            kp = part.strip().strip("：: ")
            # v1.5.21：「覆盖全部知识点」是阶段2 单元级任务的**信号值**、不是知识点名——必须排除，
            # 否则它被当作真实知识点参与掌握度归因（必然全部落空），污染 self/review 报告。
            if kp and kp != UNIT_ALL_MARK and kp not in kps:
                kps.append(kp)
    return kps, status, m.group(1)

def main():
    if len(sys.argv) < 4:
        print("用法: generate_report.py <课程目录> <学号> <task|unit|self|review> [任务名/备课主题]")
        sys.exit(1)
    course_dir, sid, level = sys.argv[1], sys.argv[2], sys.argv[3]
    arg4 = sys.argv[4] if len(sys.argv) > 4 else None  # task→任务名 / unit→备课主题

    # 会话类型映射：task/unit → lesson；self/review → 原样
    session_type = "lesson" if level in ("task", "unit") else level
    if session_type not in ("lesson", "self", "review"):
        print(f"❌ 未知报告类型: {level}（支持 task|unit|self|review）")
        sys.exit(1)

    manifest = json.loads(read(os.path.join(course_dir, "manifest.json"), "{}"))
    course_name = manifest.get("course_name", os.path.basename(course_dir))
    sdir = os.path.join(course_dir, "students", sid)
    log_all = read(os.path.join(sdir, "learning-log.md"))

    kps = []
    topic = None
    task_target = None
    if session_type == "lesson":
        done_tasks = parse_done_tasks(log_all)
        if not done_tasks:
            print("❌ learning-log 无任务完成记录（任务[备课主题] N/M 完成），请先完成学习再生成报告")
            sys.exit(1)
        if level == "task":
            task_target = find_task(done_tasks, arg4, course_dir)
            if not task_target:
                print(f"❌ 未找到任务「{arg4}」（按任务名/知识点匹配），请检查任务名称")
                sys.exit(1)
            topic = task_target["topic"]
            spec_kps = parse_spec_kps(course_dir, topic)
            kps = task_kps(task_target["name"], spec_kps)
        else:  # unit
            topic = arg4 or done_tasks[-1]["topic"]
            err = check_unit_done(done_tasks, topic)
            if err:
                print(err)
                sys.exit(1)
            kps = parse_spec_kps(course_dir, topic)
            if not kps:
                print(f"❌ 未找到备课包 specs/{topic}.md 的学习范围，请检查备课主题")
                sys.exit(1)
    else:
        kps, sess_status, chain = parse_session_kps(course_dir, sid, session_type)

    topics = parse_spec_topics(course_dir)  # 学习单元名 → 知识点列表（单元级测验范围名映射）
    log_md = filter_log_by_type(log_all, session_type, kps, topic if session_type == "lesson" else None, topics)

    # 数据门槛校验（学生主导触发前置，校验失败不生成）
    if session_type == "lesson" and level == "task":
        if not log_md.strip():
            print(f"❌ 任务「{task_target['name']}」尚无学习数据（learning-log 无该任务记录），请先完成学习再生成任务级报告")
            sys.exit(1)
    if session_type in ("self", "review"):
        if not kps and sess_status is None:
            print(f"❌ 尚无{session_type}学习会话记录（sessions/{session_type}-*.md 不存在），请先完成{'自由学习' if session_type=='self' else '复习'}学习")
            sys.exit(1)
        if sess_status != "已完成":
            print(f"❌ 当前{session_type}会话尚未完成（状态：{sess_status}），完成全部任务后再生成报告")
            sys.exit(1)
        if not log_md.strip():
            print(f"❌ learning-log 中无 {session_type} 会话知识点学习记录，请先完成学习")
            sys.exit(1)

    # 学生身份（用户级 ~/.workbuddy/student-profile.md）：**只取姓名**。
    # v1.5.46 · F4：报告正文的学号一律取课程空间目录名（= 脚本入参 sid），
    # 身份文件的学号仅用于比对告警（不一致不阻断）
    arch_path = os.path.expanduser("~/.workbuddy/student-profile.md")
    arch = read(arch_path)
    m_name = re.search(r"姓名[^：:]*[：:]\s*([^\s（(]+)", arch)
    student_name = m_name.group(1) if m_name else "—"
    warn_sid_mismatch(arch, sid, "报告")

    # v1.5.20：证据口径分流——`quizzes_scope`（本次范围）供活动统计 / 测验明细 / 综合正确率；
    # `quizzes_all`（累计）供掌握状态与待巩固清单（与学习任务工作台同口径，
    # 见 course-schema「知识点类型与掌握判定 · 证据口径 = 累计」）
    activities, quizzes_scope = parse_log(log_md)
    _, quizzes_all = parse_log(log_all)

    # 任务级总结（archives）纳入：目标测评达成 / 存在问题 / 讨论三维评价（与工作台同源）
    arch_rows = parse_archives(sdir)
    kp_arch = {}
    for kp in kps:
        kp_arch[kp] = kp_archives(kp, arch_rows)
    kp_eval = {kp: arch_eval(a, kp) for kp, a in kp_arch.items()}
    # v1.5.43：测评台账为「目标达成度」的权威源——台账有该知识点行则覆盖档案散文解析值
    # （文件不存在/无该行 → 静默沿用档案解析，存量课程行为不变）
    _led = ledger_load(sdir)
    for _kp, _v in _led["eval"].items():
        if _v and _kp in kp_eval:
            kp_eval[_kp] = _v
    disc_map = _led["disc"]
    # v1.5.18：知识点类型（specs「类型」列 / 教学目标动词推断）· 费曼定性证据 · 知识库指纹（材料新鲜度）
    spec_meta = {}
    for _t in sorted(glob.glob(os.path.join(course_dir, "specs", "*.md"))):
        spec_meta.update(parse_spec_kp_meta(course_dir, os.path.splitext(os.path.basename(_t))[0]))
    feyn_map = parse_feynman_results(log_all)
    kb_fp = kb_fingerprint(course_dir)
    stale_list = stale_materials(sdir, kb_fp)
    scope_txt = topic if topic else (kps[0] if kps else "")
    disc = disc_archive(arch_rows, scope_txt)
    feyn = feyn_archive(arch_rows, scope_txt)
    # 单元级活动评价（讨论/费曼）呈现范围：学习单元级（聚合阶段2）或任务本身是讨论/费曼
    # （task 名含活动词）或自由/复习（deep 含讨论/费曼）；讲解等单任务级不混入（防跨任务串味）
    if session_type == "lesson":
        disc = disc if (level == "unit" or (level == "task" and task_target and "讨论" in task_target["name"])) else None
        feyn = feyn if (level == "unit" or (level == "task" and task_target and ("费曼" in task_target["name"] or "复述" in task_target["name"]))) else None
    # v1.5.18：待巩固清单**派生重算**（当前加权 <60% 或证据不足）——当前的薄弱判定看它
    pending = pending_consolidation(kps, quizzes_all, topics, spec_meta, feyn_map, kp_eval, disc_map)
    # archives 的「存在问题」文字 → **历史记录（仅参考）**，不再直接充当当前薄弱判定
    arch_problems = []
    def _add_prob(p):
        if p and p not in ("无明显薄弱点", "无", "—", "-") and p not in arch_problems:
            arch_problems.append(p)
    for a in kp_arch.values():
        if a:
            _add_prob(a.get("problem", ""))
    if disc:
        _add_prob(disc.get("problem", ""))
    if feyn:
        _add_prob(feyn.get("problem", ""))
    overall_rate, (hits_all, overall_w) = overall_rate_of(quizzes_scope)
    overall_grade = grade(overall_rate) if overall_rate != "尚未测验" else "尚未测验"
    err_types = [t for t in dict.fromkeys(re.findall(r"错误类型[:：](\S+)", log_md)) if t not in ("无", "—", "-")]
    err_dist = {"概念": 0, "语法": 0, "逻辑": 0, "其他": 0}
    for m in re.finditer(r"错误类型[:：](\S+)", log_md):
        et = m.group(1)
        if "概念" in et: err_dist["概念"] += 1
        elif "语法" in et: err_dist["语法"] += 1
        elif "逻辑" in et: err_dist["逻辑"] += 1
        elif et not in ("无", "—", "-"): err_dist["其他"] += 1

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    level_label = {"lesson": "任务" if level == "task" else "学习单元", "self": "自由学习", "review": "复习"}[session_type]
    # 报告文件名：task 模式带任务名、unit 模式带学习单元名（各任务/各单元互不覆盖）
    if session_type == "lesson":
        if level == "task":
            # 文件名安全化：与 generate_workspace.safe_name 同一口径（见 course-schema「文件命名安全化规则」）——非法字符替换为 `-`、不缩略
            fname = f"学习效果报告-{safe_name(task_target['name'])}-{now[:10]}.md"
        else:
            # v1.5.41（F11）：unit 模式**带学习单元名**——修复前为「学习单元级报告-<日期>.md」，
            # 同一学生完成第二个学习单元时与本单元同名同日 → **前一个单元的报告被静默覆盖**（历史丢失）。
            fname = f"学习单元级报告-{safe_name(topic)}-{now[:10]}.md"
    else:
        fname = f"{level_label}学习报告-{now[:10]}.md"
    out = os.path.join(sdir, "reports", fname)

    lines = []
    lines.append(f"# 学习效果分析报告（{level_label}{'级' if level in ('task','unit') else ''}）\n")
    lines.append("## 1. 学习概况\n")
    lines.append("| 项目 | 内容 |")
    lines.append("|---|---|")
    lines.append(f"| 学生 | {sid}（{student_name}） |")
    lines.append(f"| 课程 | {course_name} v{manifest.get('version','—')} |")
    lines.append(f"| 学习方式 | {'备课包学习' if session_type=='lesson' else ('自由学习' if session_type=='self' else '复习回看')} |")
    if session_type == "lesson" and level == "task":
        lines.append(f"| 任务 | 任务[{topic}] {task_target['n']}/{task_target['m']}：{task_target['name']} |")
    elif session_type == "lesson":
        unit_done = sorted({t['n'] for t in parse_done_tasks(log_all) if t['topic'] == topic})
        unit_m = max(t['m'] for t in parse_done_tasks(log_all) if t['topic'] == topic)
        lines.append(f"| 学习单元 | {topic}（完成 {len(unit_done)}/{unit_m} 个任务） |")
    lines.append(f"| 报告时间 | {now} |")
    lines.append(f"| 涉及知识点 | {'、'.join(kps) if kps else '—'} |")
    lines.append(f"| 学习活动 | 讲解[{activities['讲解']}] 探索[{activities['探索']}] 费曼[{activities['费曼']}] 练习[{activities['练习']}] 讨论[{activities['讨论']}] 反思[{activities['反思']}] 测验[{activities['测验']}] |")
    if stale_list:
        lines.append(f"| 材料新鲜度 | ⚠ {len(stale_list)} 份材料的知识库已更新，内容可能过期（建议请教师重新生成）：{'、'.join(stale_list)} |")
    _pending_review = count_pending_review(log_all)
    if _pending_review:
        lines.append(f"| 待复核项 | ⚠ {_pending_review} 条（审校出口上报：内容降级 / 题目剔除）——请教师复核备课包与题库 |")
    lines.append("")
    lines.append("---\n")
    lines.append("## 2. 知识点掌握详情\n")
    lines.append("| 知识点 | 类型 | 门 | 讲解 | 探索 | 费曼 | 练习 | 讨论 | 目标测评 | 测验正确率 | 掌握状态 | 正确率评级 | 证据 | 错误类型 |")
    lines.append("|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---|")
    mastery = compute_mastery_kps(kps, quizzes_all, topics, spec_meta, feyn_map, kp_eval, disc_map)
    for i, (kp, r, g) in enumerate(mastery):
        flags = activity_flags(kp, log_md, topics)
        et = kp_err_type(kp, log_md, topics)
        ev = kp_eval.get(kp, "") or "—"
        info = kp_mastery_r(kp, quizzes_all, topics, spec_meta, feyn_map, kp_eval, disc_map)
        lines.append(f"| {kp} | {info['type']} | {info['gate']} | {flags['讲解']} | {flags['探索']} | {flags['费曼']} | {flags['练习']} | {flags['讨论']} | {ev} | {r} | {info['status']} | {g} | {info['n']} | {et} |")
    if not kps:
        lines.append("| — | — | — | — | — | — | — | — | — | — | — | — | — | — |")
    lines.append("\n**掌握状态（v1.5.18）**：**已掌握**（定量门：加权 ≥60% 且证据 ≥3 条；定性门：目标测评全部达成 或 费曼复述通过）｜ **初步达成**（加权 ≥60% 但证据 1–2 条）｜ **学习中**（加权 <60%）｜ **未开始**；**已掌握 ＋ 初步达成 均计入任务进度**\n")
    lines.append("**正确率评级**：≥80% 优秀 | ≥60% 良好 | ≥40% 需巩固 | <40% 未掌握 | ⏳ 尚未测验（定量门为**归一化递增加权正确率**；定性门显示「定性通过 / 定性未通过」）\n")
    lines.append("---\n")
    # 按知识点深度量化（第 3/4/5 段共用）
    stage_rows = [kp_stage_status(kp, log_md, quizzes_scope, topics) for kp in kps]
    quiz_rows = [kp_quiz_detail(kp, quizzes_scope, log_md, topics) for kp in kps]
    loop_full = sum(1 for s in stage_rows if s["done"] == 3)
    loop_partial = sum(1 for s in stage_rows if s["done"] in (1, 2))
    loop_none = sum(1 for s in stage_rows if s["done"] == 0)

    lines.append("## 3. 过程性数据分析\n")
    lines.append("> 按知识点量化「理解 → 应用 → 检验」三阶段学习闭环完整度。\n")
    lines.append("| 知识点 | 理解(讲解/探索/费曼) | 应用(练习/讨论) | 检验(测验) | 闭环完整度 | 测验次数 |")
    lines.append("|:---|:---:|:---:|:---:|:---:|:---:|")
    for kp, s in zip(kps, stage_rows):
        m_u = "✓" if s["understand"] else "—"
        m_a = "✓" if s["apply"] else "—"
        m_v = "✓" if s["verify"] else "—"
        depth = "完整(3/3)" if s["done"] == 3 else ("部分(%d/3)" % s["done"] if s["done"] else "未开始")
        lines.append(f"| {kp} | {m_u} | {m_a} | {m_v} | {depth} | {s['quiz_count']} |")
    if not kps:
        lines.append("| — | — | — | — | — | — |")
    lines.append(f"\n- **过程特征**：{len(kps)} 个知识点中，{loop_full} 个形成完整学习闭环（理解→应用→检验）、{loop_partial} 个存在环节缺失、{loop_none} 个尚未开始学习。\n")
    lines.append("---\n")

    lines.append("## 4. 测验结果分析\n")
    lines.append("### 按知识点测验深度\n")
    lines.append("| 知识点 | 测验次数 | 首次正确率 | 最近正确率 | 变化趋势 | 错误类型 | 掌握度 |")
    lines.append("|:---|:---:|:---:|:---:|:---:|:---|:---|")
    for kp, q in zip(kps, quiz_rows):
        lines.append(f"| {kp} | {q['count']} | {q['first']} | {q['last']} | {q['trend']} | {q['err']} | {q['grade']} |")
    if not kps:
        lines.append("| — | — | — | — | — | — | — |")
    # v1.5.21：标注口径（最近 ≤5 次证据的递增加权，与掌握度同一算法）——数字一致才不可疑
    _w_note = f"（最近 {min(len(hits_all), 5)} 次证据的递增加权正确率，与掌握度同口径）" if hits_all else ""
    lines.append(f"\n**综合正确率**：{overall_rate}{_w_note} → 掌握度评级：**{overall_grade}**\n")
    lines.append(f"**错误类型分布**：概念 {err_dist['概念']} 次、语法 {err_dist['语法']} 次、逻辑 {err_dist['逻辑']} 次、其他 {err_dist['其他']} 次\n")
    lines.append("### 逐次测验明细\n")
    lines.append("| 测验 | 摘要 | 正确率 | 掌握度 |")
    lines.append("|:---|:---|:---:|:---|")
    for i, q in enumerate(quizzes_scope, 1):
        lines.append(f"| 第{i}次 | {q['line']} | {q['rate']} | {grade(q['rate']) if q['rate']!='—' else '—'} |")
    if not quizzes_scope:
        lines.append("| — | 暂无测验 | — | — |")
    lines.append("\n---\n")

    lines.append("## 5. 综合评价\n")
    if disc:
        lines.append("### 问题讨论评价\n")
        if disc.get("mastery"):
            lines.append(f"- **达标题数 / 三维评价**：{disc['mastery']}")
        if disc.get("summary"):
            lines.append(f"- **讨论要点**：{disc['summary']}")
        if disc.get("problem"):
            lines.append(f"- **薄弱环节**：{disc['problem']}")
        if disc.get("advice"):
            lines.append(f"- **学习建议**：{disc['advice']}")
        lines.append("")
    if feyn:
        lines.append("### 费曼复述评价\n")
        if feyn.get("mastery"):
            lines.append(f"- **复述质量**：{feyn['mastery']}")
        if feyn.get("summary"):
            lines.append(f"- **复述要点**：{feyn['summary']}")
        if feyn.get("problem"):
            lines.append(f"- **存在问题**：{feyn['problem']}")
        if feyn.get("advice"):
            lines.append(f"- **学习建议**：{feyn['advice']}")
        lines.append("")
    lines.append("### 学习行为特点\n")
    # 学习偏好解析（v1.5.32 重写）：按行标签取「中文名」，**列序无关**。
    # 旧实现按**固定列序**匹配（把存储值当作第 2 列），与实际表（字段 | 中文名 |
    # 存储值 | 配置时间）**恒不匹配** → 静默回退硬编码默认值
    # （学生选的路线/风格与默认值不同时，报告显示错误值且不报错）。
    # 限定在「## 学习偏好」与「## 边界提示」之间，取值口径与工作台成对。
    profile_md = read(os.path.join(sdir, "profile.md"))
    prefs_section = profile_md.split("## 边界提示")[0] if "## 边界提示" in profile_md else profile_md
    warn_pref_missing(prefs_section, os.path.join(sdir, "profile.md"))
    _route_id, _route_zh = pref_row(prefs_section, "学习路线")
    _style_id, _style_zh = pref_row(prefs_section, "交流风格")
    route = _route_zh or "标准路线"
    style = _style_zh or "苏格拉底引导"
    lines.append(f"- **学习路线**：{route}")
    lines.append(f"- **交流风格**：{style}（依据本课程偏好 course/<course_id>/students/<学号>/profile.md）")
    weak_all = [f"{p['name']}（{p['status']}）" for p in pending] + list(err_types)
    weak_uniq = []
    for w in weak_all:
        if w not in weak_uniq:
            weak_uniq.append(w)
    lines.append(f"- **薄弱点（派生重算）**：{'、'.join(weak_uniq) if weak_uniq else '待学习进一步检验'}——按**当前证据**判定，后续证据达标即自动移出\n")
    if arch_problems:
        lines.append(f"- **历史问题记录（仅参考，非当前判定）**：{'、'.join(arch_problems)}\n")
    lines.append("### 知识点学习效果量化\n")
    lines.append("| 知识点 | 掌握度 | 闭环完整度 | 主要错误类型 | 效果评价 |")
    lines.append("|:---|:---:|:---:|:---|:---|")
    for kp, s, q in zip(kps, stage_rows, quiz_rows):
        depth = "完整" if s["done"] == 3 else ("部分" if s["done"] else "未开始")
        rate_txt = f"({q['last']})" if q["last"] != "—" else ""
        lines.append(f"| {kp} | {q['grade']}{rate_txt} | {depth}({s['done']}/3) | {q['err']} | {kp_eval_text(q, s)} |")
    if not kps:
        lines.append("| — | — | — | — | — |")
    lines.append("")
    lines.append("### 学习建议\n")
    if overall_rate != "尚未测验":
        lines.append(f"1. 当前整体掌握度 {overall_grade}（正确率 {overall_rate}），建议针对错误类型（{'、'.join(err_types) if err_types else '概念性'}）做针对性巩固练习")
    else:
        lines.append("1. 尚未完成测验，建议先完成当前任务再生成报告")
    order = parse_concept_order(course_dir)
    # v1.5.41（F8）：与掌握表同源——把类型/费曼/档案三项定性证据一并传入，避免「已掌握却建议学习」
    rec = recommend_next(order, quizzes_all, topics, spec_meta, feyn_map, kp_eval, disc_map)
    lines.append("2. 下一步推荐：" + (rec if rec else "课程未配置概念图推荐顺序，建议按知识库自由选择新知识点"))
    # 3. 针对性建议：目标测评未全达成 / 讨论评价薄弱 → 引用学习过程语义建议（与工作台任务卡同源）
    # v1.5.43（F15）：① 必须传 kp——整体学习档案「掌握情况」按知识点分列明细写在**同一行**，
    #   不传 kp 会取全文首个判定值 → 已全部达成的知识点被误判未达成、建议逐字重复（实测 2 条同文）；
    # ② 同文本建议**合并为一条**（多个知识点共用一份单元级建议时，逐条列举会造成逐字重复）。
    targeted = []
    _advice_kps = {}
    for kp, a in kp_arch.items():
        if not a or not a.get("advice"):
            continue
        ev = arch_eval(a, kp)
        if ev and ev in ("部分达成", "未达成", "部分理解", "需要重新讲解"):
            _advice_kps.setdefault(a["advice"], []).append(kp)
    for _adv, _kps in _advice_kps.items():
        targeted.append(f"{'/'.join(_kps)}：{_adv}")
    if disc and disc.get("advice"):
        targeted.append(f"讨论：{disc['advice']}")
    if feyn and feyn.get("problem") and feyn.get("problem") not in ("无明显薄弱点", "无", "—", "-") and feyn.get("advice"):
        targeted.append(f"费曼复述：{feyn['advice']}")
    if targeted:
        lines.append("3. 针对性建议（来自目标测评、讨论与费曼评价）：" + "；".join(dict.fromkeys(targeted)))
    lines.append("")
    lines.append("### 推荐视频\n")
    videos = parse_kb_videos(course_dir, kps)
    # 超链接显示文本用知识点名称（Markdown [知识点](URL)），不用裸 URL
    hit = [f"- [{kp}]({videos[kp]})" for kp in kps if kp in videos]
    if hit:
        lines.extend(hit)
        lines.append("")
    else:
        lines.append("- 当前知识点暂无推荐视频（知识库视频链接未配置，可要求教师补充）\n")
    lines.append("> 本报告基于记忆系统累积数据生成，反馈教师用于精准化教学决策，不修改备课包。")

    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"✅ 学习报告已生成: {out}")
    print(f"   学习方式: {session_type} | 知识点: {len(kps)} | 测验: {len(quizzes_scope)} | 综合掌握度: {overall_grade}")

    # 报告生成后自动刷新学习工作台（课程总览）（含全部学习任务详情，默认模式自动带出）
    ws_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                             "learning-platform", "scripts", "generate_workspace.py")
    if os.path.isfile(ws_script):
        try:
            import subprocess
            subprocess.run([sys.executable, ws_script, course_dir, sid],
                           check=False, capture_output=True)
            print("   ✅ 学习工作台（课程总览）+ 学习任务详情已自动更新（报告区即时出现新报告）")
        except Exception:
            pass  # 工作台刷新失败不阻断报告生成

if __name__ == "__main__":
    main()
