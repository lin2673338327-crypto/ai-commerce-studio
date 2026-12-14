# 商品主图工作台

![工作台模拟会话](screenshots/workbench.png)

将商品属性录入、提示词优化、商品图生成和图片保存分成独立阶段。Worker 记录模型返回时间，保存失败后在有效窗口内只重试转存。超过窗口则提示重新生成可能计费。外部结果持久化之前发生故障仍可能造成重复请求。

## 离线测试

在独立 Python 环境安装后端依赖并运行：

~~~sh
python -m pip install -r backend/requirements.txt
python backend/test_recovery.py
~~~

测试不需要真实服务。网页截图使用模拟会话。前端在 frontend 目录执行 `npm ci`、`npm run dev`。登录和完整业务流程依赖后端。

## 集成环境

在授权的隔离环境中，通过进程环境变量提供 DATABASE_URL、APP_SESSION_SECRET、ARK_API_KEY、MINIO_ENDPOINT、MINIO_ACCESS_KEY、MINIO_SECRET_KEY、MINIO_BUCKET 和 SEED_USER_PASSWORD。不要将真实值提交到仓库。

仅在全新测试库中，进入 backend 运行 `python -m app.dbinit` 初始化，再分别启动 `python -m app.main` 和 `python -m app.worker`。后端默认使用 8000 端口，与运营周报分开运行。真实模型调用可能计费。

![登录页](screenshots/login.png)
