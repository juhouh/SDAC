# MTT智能学伴（Learning Buddy）

教学智能体**学生侧角色**。基于共享内核 teaching-core 工作，导入教师课程包与备课包，规范约束下个性化学习。

## 能力

- **课程包导入**：course-import 校验 manifest/schema/完整性，生成个人学习课程（教师内容只读）
- **学生身份 + 本课程偏好**：专业（用户级身份，一次建立）+ 学习路线/交流风格/节奏等（本课程偏好，每课独立），规范包优先
- **按备课包学习**（learning-chain 提供）：explain/explore/practice/feynman/discuss/guided-discuss/quiz 等活动集
- **学习报告**：任务级（会话结束）+ 学习单元级（学习单元完成），反馈教师精准化教学

## 使用

```
导入课程《Python 程序设计》并配置我的个性化学习偏好
按老师的备课包开始学习
生成本学习单元的学习报告
```

## 权限边界

学生角色**物理锁定**备课/发布能力（未绑定 prepare/publish Skill），学习规范包只读，个性化配置独立叠加。
