# AI 商品主图工作台

电商运营人员录入商品属性、规划提示词并生成主图。**如果模型已经返回图片，但保存失败，工作台会判断能否只重试保存，避免不必要的再次生成。**

比赛原型 · 模拟会话截图 · Vue 3 / FastAPI / PostgreSQL / MinIO

[查看恢复案例](docs/case-study.md) · [阅读离线测试](backend/test_recovery.py) · [查看登录页](screenshots/login.png)

![商品主图工作台的模拟会话](screenshots/workbench.png)

## 一张图片要经过哪些步骤？

用户在工作台整理商品卖点和画面要求，确认提示词后发起任务。后端记录任务，独立的 Worker 调用图像模型，再把临时结果转存到对象存储。生成完成和素材保存成功是两个不同的状态。

```mermaid
flowchart LR
    A[Vue 工作台] --> B[FastAPI]
    B --> C[(PostgreSQL)]
    D[Worker] <--> C
    D --> E[图像生成服务]
    E -->|临时图片地址| D
    D -->|转存图片| F[(MinIO)]
```

| 发生了什么 | 恢复策略 |
|---|---|
| 临时地址已记录，仍在有效窗口内 | 重试转存，复用原图 |
| 临时地址已过期 | 提示重新生成可能产生费用 |
| 外部模型已返回，但系统还没记录结果就中断 | 无法保证找回原图，仍有重复请求风险 |

## 先用离线测试验证恢复逻辑

在仓库根目录使用独立 Python 环境执行。测试模拟外部依赖，无需真实模型、数据库或对象存储。

```sh
python -m pip install -r backend/requirements.txt
python backend/test_recovery.py -v
```

预期 6 项测试通过。重点看 `test_only_save`，它同时检查保存操作发生了一次、模型没有被调用。[查看时间窗口、断言和验证边界](docs/case-study.md)。

## 启动前端

```sh
cd frontend
npm ci
npm run dev
```

打开[本机前端](http://127.0.0.1:5173/)。单独启动前端只能加载界面，登录和完整生成流程需要后端。首页截图来自模拟会话。

## 完整集成环境

仅在授权的隔离环境中使用全新测试库。真实模型调用可能计费。通过进程环境变量提供以下配置，不要提交实际值。

| 用途 | 变量 |
|---|---|
| 数据库与会话 | `DATABASE_URL`、`APP_SESSION_SECRET`、`SEED_USER_PASSWORD` |
| 图像生成 | `ARK_API_KEY` |
| 对象存储 | `MINIO_ENDPOINT`、`MINIO_ACCESS_KEY`、`MINIO_SECRET_KEY`、`MINIO_BUCKET` |

安装后端依赖后，在 `backend/` 下运行一次 `python -m app.dbinit` 初始化全新测试库。然后在同一目录的两个终端分别运行 `python -m app.main` 和 `python -m app.worker`，两者都需要上述配置。后端默认使用 8000 端口，请与周报工作台错开运行。

## 代码导航

| 关注点 | 入口 |
|---|---|
| 用户怎样配置商品图？ | [工作台](frontend/src/views/WorkbenchView.vue) · [提示词规划](backend/app/planning.py) |
| 哪些图片可以重试保存？ | [任务判断](backend/app/tasks.py) |
| 谁实际执行生成与保存？ | [Worker](backend/app/worker.py) |
| 外部接口在哪里？ | [图像模型](backend/app/ark.py) · [对象存储](backend/app/storage.py) |
