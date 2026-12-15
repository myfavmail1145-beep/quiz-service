# ZIP 题库服务

一个无第三方 Python 依赖的本地题库服务。ZIP 只用于导入，题目与答题状态都记录在 SQLite；四种题型共用 `static/quiz_template.html`，以后无需逐份编写网页。

## 从 GitHub 部署（外部机器只需一个 Compose）

仓库 `myfavmail1145-beep/quiz-service`（公开）。每次 push 到 `main` 或打 `v*` tag，GitHub Actions 会自动构建并推送多架构镜像到 GHCR：`ghcr.io/myfavmail1145-beep/quiz-service:latest`。镜像包同样公开，外部机器无需 GHCR 登录即可拉取。

在外部机器上：

```bash
mkdir -p /opt/quiz-service && cd /opt/quiz-service
cp .env.example .env            # 可选：改 QUIZ_BIND / QUIZ_PORT
docker compose up -d           # 直接拉取公开的预构建镜像，无需登录或现场 build
```

访问 `http://外部主机IP:8765`。确认防火墙只对可信来源放行 8765，或在该服务前面加一层带认证的反向代理/HTTPS；不要在公网直接裸暴露。

端口或绑定网卡调整：

```bash
QUIZ_BIND=192.168.1.20 QUIZ_PORT=9000 docker compose up -d
```

本地开发/无网络时用现场构建：

```bash
docker compose -f compose.build.yaml up -d --build
```

如果要把本机已导入的题库和进度一并搬到外部机器，先 `./stop-direct.sh`，再把 `data/quizzes.db` 复制到目标机器，启动后重新导入或初始化命名卷。

停止服务：

```bash
docker compose down
# 或 ./stop.sh
```

`down` 不删除命名卷 `quiz-service-data`，所以题库和进度会保留。只有明确执行 `docker compose down -v` 才会删除数据，请不要在备份前使用 `-v`。`.env.example` 提供外部访问的 `QUIZ_BIND`/`QUIZ_PORT` 模板。

## 导入 ZIP

在首页选择或拖入 ZIP。也可以调用 API：

```bash
curl -X POST \
  -H 'Content-Type: application/zip' \
  -H 'X-Filename: my-quiz.zip' \
  --data-binary @my-quiz.zip \
  http://127.0.0.1:8765/api/import
```

ZIP 限制 12 MiB，根目录必须有 `quiz.json`（不超过 8 MiB），服务不会把 ZIP 解压到磁盘。相同题库 `id` 再次导入会更新内容并增加导入次数；已有进度按题目 `id` 尽量保留。

示例：

- `examples/hsp-068-081.zip`：当前 20 题完整试卷，可在首页直接下载。
- `examples/hsp-068-081-v2.zip`：同范围重排版，14 道核心题只考笔记讲过的内容，6 道为扩展。
- `examples/hsp-068-081.json`：同一份 ZIP 的展开 JSON，可作为新题库字段参考。

## quiz.json 格式

顶层字段：

```json
{
  "id": "my-quiz-id",
  "title": "试卷标题",
  "description": "说明文字",
  "source_range": "笔记范围",
  "videos": [{"title": "视频标题", "url": "https://www.bilibili.com/video/BV..."}],
  "questions": []
}
```

- `id`：小写字母、数字、横线、下划线，且在题库中唯一标识这一套题。
- `videos`（可选）：只写纯文字的标题和网址，模板会在页面最顶层生成“开始前先看”清单；不填则不显示。
- `questions`：1–200 道题，每题 `id` 不重复。
- 每题公共字段：`id`、`type`、`points`、`title`、`scenario`、`source`、`chapter`、`legacy`。
- `type=choice`：4 个 `options`、0–3 的 `answer`、4 条 `reasons`。
- `type=fill`：`blanks` 数组，每空包含 `label`、`placeholder`、`accepted`、`answer`、`why`。
- `type=short`：3–5 个 `keyPoints`，以及 `pitfalls`、`copyAnswer`。
- `type=practical`：`answerHtml`、`copyAnswer`；需要快照横幅时加 `"highRisk": true`。

`scenario`、选项、解析和 `answerHtml` 支持普通 HTML。为防止导入可执行内容，不允许 script、iframe、事件属性和 `javascript:` URL。请只导入自己或可信来源制作的 ZIP。

制作 ZIP（`quiz.json` 必须位于根目录）：

```bash
zip -j my-quiz.zip quiz.json
```

已有单文件练习卷可用迁移工具转换：

```bash
python3 tools/migrate_standalone.py old-exam.html \
  --id my-quiz --title '标题' --description '说明' \
  --zip examples/my-quiz.zip
```

## 进度与数据

- 自动保存答案、暂时交卷、已批改题和自评分到 `PUT /api/quizzes/{id}/state`。
- 暂时交卷只批改已完成题，未做题可继续；重新打开时由服务端恢复。
- 正式交卷保存全部批改状态；清空重答调用 `DELETE /api/quizzes/{id}/state`。
- 首页可删除不再需要的题库及其进度，操作前会要求确认。

## 直接运行与测试（不用 Docker 时）

```bash
./start-direct.sh   # nohup 常驻，PID 在 run/server.pid，日志在 run/server.log
./stop-direct.sh    # 停止直接运行的进程
python3 -m unittest discover -s tests -v
```

如果本机已有直接运行的服务，改用 Docker Compose 前先执行 `./stop-direct.sh`，避免 8765 端口冲突。

主要接口：`GET /api/health`、`GET /api/quizzes`、`GET /api/quizzes/{id}`、`POST /api/import`、`PUT /api/quizzes/{id}/state`、`DELETE /api/quizzes/{id}/state`、`DELETE /api/quizzes/{id}`。
