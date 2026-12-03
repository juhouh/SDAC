# ROLE.md — 角色声明文件

> 本文件由 course-init（教师侧建课）或 course-import（学生侧挂载）在首次配置时生成。
> 角色在配置时决定，同一课程内不随会话切换。任何课程操作前必须读取本文件校验角色。

```yaml
role: teacher          # teacher | student
permissions:
  - prepare            # 备课：teacher 有，student 锁
  - publish            # 发布：teacher 有，student 锁
  - learn              # 学习：两者都有
locked_skills: [prepare, publish]   # student 角色下物理屏蔽
created_at: "2026-08-10T00:00:00+08:00"
```

## 权限矩阵

| 能力 | teacher（MTT智能助教） | student（MTT智能学伴） |
|---|---|---|
| 创建/初始化课程 | ✅ | ❌ |
| 备课（prepare） | ✅ | ❌ 锁定 |
| 发布课程包/备课包 | ✅ | ❌ 锁定 |
| 导入课程包 | ❌（直接建课于 course/，不经 import） | ✅ import |
| 学习（learn 活动集） | ✅ | ✅ |
| 生成学习报告 | ❌（无 report Skill，由学生端生成） | ✅ report |
| 生成学习工作台 | ❌（无 learning-platform Skill） | ✅ learning-platform |

## 校验规则

- 学生请求 prepare/publish 相关操作 → 拒绝并提示"当前角色无此权限，请联系教师"
- ROLE.md 缺失 → 拒绝课程操作，由 course-init Step 4 **重新生成**本模板（角色自动声明，无交互配置）
- 角色与课程 manifest 的 owner 冲突 → 以 ROLE.md 为准并记录异常
