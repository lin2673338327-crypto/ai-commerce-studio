# 商品主图的生成与保存

[产品演示](../README.md) · [恢复案例](case-study.md)

一次任务可以包含多张图。一张图已取得临时地址时，其他图片可能还在生成。系统按图片记录进度，再汇总为任务状态，方便只恢复中断的步骤。

```mermaid
sequenceDiagram
    participant UI as 工作台
    participant API as 接口服务
    participant DB as PostgreSQL
    participant W as Worker
    participant M as 图像模型
    participant S as MinIO
    UI->>API: 提交生成方案
    API->>DB: 写入任务和图片记录
    W->>DB: 领取排队任务
    W->>M: 请求生成
    M-->>W: 临时图片地址
    W->>DB: 记录地址、生成时间与待转存动作
    W->>S: 下载后转存
    alt 保存成功
        W->>DB: 更新图片结果
    else 保存失败
        W->>DB: 记录失败阶段和恢复信息
    end
    W->>DB: 汇总任务状态
```

## 从一次失败定位到代码

1. **任务一直排队**。检查 [Worker](../backend/app/worker.py) 是否在运行。`claim_one` 使用 PostgreSQL 的 `FOR UPDATE SKIP LOCKED`，跳过其他事务锁定的任务。
2. **模型已返回，素材未保存**。`run_image` 先记录 `ark_temp_url`、`generated_at` 和待执行动作，再调用 `_persist`。恢复时由[任务规则](../backend/app/tasks.py)检查地址和时间窗口。
3. **执行进程中断**。从 `recover_stuck_tasks` 查起。已记录地址的上传中图片可进入转存路径。如果中断发生在模型返回与记录落库之间，仍可能再次请求模型。

## 目录与接口

| 层次 | 源码 | 职责 |
|---|---|---|
| 前端 | [工作台](../frontend/src/views/WorkbenchView.vue) · [请求封装](../frontend/src/api.js) | 编辑商品属性和画面要求 |
| 后端 | [路由](../backend/app/routes.py) · [方案规划](../backend/app/planning.py) | 接收请求并组织生成方案 |
| 数据 | [表结构](../backend/app/schema.sql) · [任务逻辑](../backend/app/tasks.py) | 图片状态、恢复动作与任务汇总 |
| 外部服务 | [模型适配](../backend/app/ark.py) · [存储适配](../backend/app/storage.py) | 模型调用、图片下载与对象存储 |
| 测试 | [恢复用例](../backend/test_recovery.py) | 检查转存重试路径是否重复调用模型 |

仓库根目录运行 `python backend/test_recovery.py -v`。其中 `test_only_save` 检查保存发生一次且模型调用为零。
