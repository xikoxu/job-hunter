# 安装指南

## 前置条件

- Docker & Docker Compose
- Python 3.10+（仅 matcher 需要）

## 快速开始

```bash
# 1. 克隆项目
git clone https://github.com/your-username/job-hunter.git
cd job-hunter

# 2. 配置环境变量
cp .env.example .env
# 编辑 .env，填入你的 LLM API key

# 3. 启动爬虫服务
docker compose -p job-hunter up -d

# 4. 验证启动成功
curl http://localhost:8850/health
# 返回: {"status":"ok","service":"job-hunter-scraper"}

# 5. 进入登录流程
#    请参考 login-guide.md
```

## 配置说明

| 环境变量 | 说明 |
|----------|------|
| `LLM_API_KEY` | LLM API 密钥（OpenAI 兼容接口）|
| `LLM_API_BASE` | API 地址，默认 `https://api.openai.com/v1` |
| `LLM_MODEL` | 模型名，默认 `gpt-4o-mini` |

支持任何兼容 OpenAI 接口的 API 提供商，例如：

- **OpenAI**: `https://api.openai.com/v1`
- **DeepSeek**: `https://api.deepseek.com/v1`
- **通义千问**: `https://dashscope.aliyuncs.com/compatible-mode/v1`

## 目录结构

```
job-hunter/
├── scraper/          # Docker 爬虫服务
│   ├── Dockerfile
│   ├── requirements.txt
│   └── server.py
├── matcher/          # 简历匹配模块（Python 库）
│   ├── __init__.py
│   └── matcher.py
├── docker-compose.yml
├── .env.example
└── docs/
```

## 基本用法

```python
import asyncio
from matcher.matcher import ResumeMatcher

async def main():
    matcher = ResumeMatcher()
    matcher.load_resume_from_file("resume.txt")

    # 从爬虫抓取的内容
    job = {
        "title": "AI 工程师",
        "company": "某公司",
        "url": "https://example.com/job/123",
        "description": "岗位描述内容...",
    }

    result = await matcher.match(**job)
    print(f"匹配度: {result.match_score}/100")
    print(f"总结: {result.summary}")

asyncio.run(main())
```
