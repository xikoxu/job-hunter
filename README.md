# Job Hunter 🔍

> 基于 CDP 的可视化登录爬虫 + AI 简历匹配工具。
> 
> 专为中国招聘网站设计——无需 API，只需一次手动登录。

## 痛点

猎聘、BOSS直聘等中国招聘网站：
- ❌ 没有公开 API
- ❌ 需要登录才能查看完整内容
- ❌ 验证码、短信验证让自动化登录不可行

**Job Hunter 的解法**：在 Docker 容器中运行一个 Chromium 浏览器，你通过 `chrome://inspect` 远程登录一次，登录态持久化保存。之后所有的爬虫请求都共享这个登录态，无需重复登录。

## 功能

| 功能 | 说明 |
|------|------|
| ✅ 可视化登录 | `chrome://inspect` → 手动登录一次 |
| ✅ 登录态持久化 | 重启容器不丢失 |
| ✅ 网页抓取 | Crawl4AI 引擎，返回 Markdown 内容 |
| ✅ 简历匹配 | LLM 分析简历与岗位匹配度 |
| ✅ 全本地运行 | 数据不出本地，隐私安全 |

## 快速开始

```bash
# 1. 启动
docker compose -p job-hunter up -d

# 2. 登录（一次性操作）
# 打开 chrome://inspect → Configure → localhost:9222 → inspect
# 在 DevTools 中登录目标网站

# 3. 抓取
curl -X POST http://localhost:8850/crawl/url \
  -H 'Content-Type: application/json' \
  -d '{"url": "https://example.com/jobs"}'
```

## 项目结构

```
job-hunter/
├── scraper/           # Docker 爬虫服务 (Crawl4AI + CDP)
├── matcher/           # 简历匹配 Python 库
├── docker-compose.yml
├── docs/
│   ├── setup.md       # 安装指南
│   ├── login-guide.md # 登录教程
│   └── architecture.md # 架构设计
└── examples/
```

详细说明请见 [docs/](docs/)。

## 安全

- CDP 端口仅绑定 `127.0.0.1`，外部不可访问
- API key 通过 `.env` 传入，代码中不硬编码
- `.gitignore` 已排除 `.env`、`chrome-profile/`

## License

MIT
