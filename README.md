# AI 商品主图工作台

电商运营人员录入商品属性、规划提示词并生成主图。**如果模型已经返回图片，但保存失败，工作台会判断能否只重试保存，避免不必要的再次生成。**

Vue 3 / FastAPI / PostgreSQL / MinIO

[系统架构与目录](docs/architecture.md) · [查看恢复案例](docs/case-study.md) · [阅读离线测试](backend/test_recovery.py) · [查看登录页](https://cdn.jsdelivr.net/gh/lin2673338327-crypto/ai-commerce-studio@33967da3f244b26f3751c1e6dd8f14f73d6496c4/screenshots/login.png) · [登录页原图](screenshots/login.png)

## 商品主图制作示例

以下是商品录入示例（测试数据），工作台截图来自模拟会话。

| 操作 | 示例 |
|---|---|
| 填写商品属性 | 米白帆布托特包，棕色提手，正面有外袋 |
| 确认画面要求 | 浅灰背景，正面居中，保留提手和外袋，不添加文字 |
| 验收素材 | 核对款式和颜色，再确认图片已保存 |

![商品主图工作台](https://cdn.jsdelivr.net/gh/lin2673338327-crypto/ai-commerce-studio@33967da3f244b26f3751c1e6dd8f14f73d6496c4/screenshots/workbench.png)

[查看大图](https://cdn.jsdelivr.net/gh/lin2673338327-crypto/ai-commerce-studio@33967da3f244b26f3751c1e6dd8f14f73d6496c4/screenshots/workbench.png) · [仓库原图](screenshots/workbench.png)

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

## 安装后端依赖与运行离线测试

```sh
python -m pip install -r backend/requirements.txt
python backend/test_recovery.py -v
```

## 启动前端

```sh
cd frontend
npm ci
npm run dev
```

打开[本机前端](http://127.0.0.1:5173/)。登录和生成图片需要启动后端。

## 完整集成环境

通过环境变量配置以下服务。调用图像生成模型可能产生费用。

| 用途 | 变量 |
|---|---|
| 数据库与会话 | `DATABASE_URL`、`APP_SESSION_SECRET`、`SEED_USER_PASSWORD` |
| 图像生成 | `ARK_API_KEY` |
| 对象存储 | `MINIO_ENDPOINT`、`MINIO_ACCESS_KEY`、`MINIO_SECRET_KEY`、`MINIO_BUCKET` |

安装后端依赖后，在 `backend/` 下运行一次 `python -m app.dbinit` 初始化全新测试库。然后在同一目录的两个终端分别运行 `python -m app.main` 和 `python -m app.worker`，两者都需要上述配置。后端默认使用 8000 端口。

## 代码导航

| 关注点 | 入口 |
|---|---|
| 用户怎样配置商品图？ | [工作台](frontend/src/views/WorkbenchView.vue) · [提示词规划](backend/app/planning.py) |
| 哪些图片可以重试保存？ | [任务判断](backend/app/tasks.py) |
| 谁实际执行生成与保存？ | [Worker](backend/app/worker.py) |
| 外部接口在哪里？ | [图像模型](backend/app/ark.py) · [对象存储](backend/app/storage.py) |
