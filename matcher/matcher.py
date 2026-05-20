"""
Resume Matcher — 简历与岗位匹配分析。

通过 LLM（OpenAI 兼容接口）分析简历内容与岗位描述的匹配程度。
支持从 PDF 或纯文本导入简历，对比抓取到的岗位信息，输出匹配评分与建议。
"""
import json
import logging
import os
from dataclasses import dataclass, asdict
from typing import Optional

logger = logging.getLogger("job-hunter-matcher")


@dataclass
class MatchResult:
    job_title: str
    company: str
    url: str
    match_score: int  # 0-100
    strengths: list[str]
    gaps: list[str]
    summary: str


class ResumeMatcher:
    """Compare a resume against job descriptions using an LLM."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_base: Optional[str] = None,
        model: Optional[str] = None,
    ):
        self.api_key = api_key or os.getenv("LLM_API_KEY", "")
        self.api_base = (api_base or os.getenv("LLM_API_BASE", "https://api.openai.com/v1")).rstrip("/")
        self.model = model or os.getenv("LLM_MODEL", "gpt-4o-mini")

        if not self.api_key:
            raise ValueError(
                "LLM_API_KEY not set. Copy .env.example to .env and fill in your key, "
                "or set the LLM_API_KEY environment variable."
            )

    # ── Resume management ──────────────────────────────────

    _resume_text: str = ""

    def load_resume(self, text: str):
        """Load resume content from plain text."""
        self._resume_text = text.strip()

    def load_resume_from_file(self, path: str):
        """Load resume from a text file."""
        with open(path, encoding="utf-8") as f:
            self._resume_text = f.read().strip()

    def has_resume(self) -> bool:
        return bool(self._resume_text)

    # ── Matching ────────────────────────────────────────────

    async def match(self, job_title: str, company: str, url: str, job_description: str) -> MatchResult:
        """Analyze how well a job posting matches the loaded resume."""
        if not self.has_resume():
            raise RuntimeError("No resume loaded. Call load_resume() first.")

        prompt = f"""你是一个专业的求职顾问。请分析以下简历与岗位的匹配程度。

## 简历
{self._resume_text}

## 岗位信息
- 公司: {company}
- 职位: {job_title}
- 描述: {job_description[:3000]}

请以 JSON 格式输出分析结果（不要包含 ```json 标记，只输出纯 JSON）：

{{
  "match_score": <0-100 整数>,
  "strengths": ["匹配优势1", "匹配优势2", ...],
  "gaps": ["差距或不足1", ...],
  "summary": "<一句话总结>"
}}

评分标准：
- 80-100: 高度匹配，几乎完全符合要求
- 60-79: 较匹配，部分要求符合
- 40-59: 一般，有多个差距
- 0-39: 不匹配
"""

        import aiohttp

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
        }

        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{self.api_base}/chat/completions",
                headers=headers,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise RuntimeError(f"LLM API error {resp.status}: {text}")
                data = await resp.json()

        content = data["choices"][0]["message"]["content"]

        # Parse JSON from response
        try:
            result = json.loads(content)
        except json.JSONDecodeError:
            # Try to extract JSON from markdown code block
            import re
            match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", content, re.DOTALL)
            if match:
                result = json.loads(match.group(1))
            else:
                logger.error("Failed to parse LLM response: %s", content[:200])
                raise

        return MatchResult(
            job_title=job_title,
            company=company,
            url=url,
            match_score=result.get("match_score", 0),
            strengths=result.get("strengths", []),
            gaps=result.get("gaps", []),
            summary=result.get("summary", ""),
        )

    async def match_batch(
        self, jobs: list[dict]
    ) -> list[MatchResult]:
        """Analyze multiple jobs against the resume."""
        results = []
        for job in jobs:
            try:
                result = await self.match(
                    job_title=job.get("title", ""),
                    company=job.get("company", ""),
                    url=job.get("url", ""),
                    job_description=job.get("description", ""),
                )
                results.append(result)
            except Exception as e:
                logger.error("Match failed for %s: %s", job.get("url"), e)
                results.append(MatchResult(
                    job_title=job.get("title", ""),
                    company=job.get("company", ""),
                    url=job.get("url", ""),
                    match_score=0,
                    strengths=[],
                    gaps=[],
                    summary=f"Error: {e}",
                ))
        return sorted(results, key=lambda r: r.match_score, reverse=True)

    def format_report(self, results: list[MatchResult]) -> str:
        """Format match results as a readable markdown report."""
        lines = ["# 岗位匹配报告\n", f"共分析 {len(results)} 个岗位\n"]

        for i, r in enumerate(results, 1):
            score_bar = "█" * (r.match_score // 10) + "░" * (10 - r.match_score // 10)
            lines.append(f"---\n")
            lines.append(f"## {i}. {r.job_title} @ {r.company}\n")
            lines.append(f"**匹配度**: {r.match_score}/100  {score_bar}\n")
            lines.append(f"**链接**: {r.url}\n")
            lines.append(f"**总结**: {r.summary}\n")
            if r.strengths:
                lines.append("\n**优势**:\n")
                for s in r.strengths:
                    lines.append(f"- ✅ {s}\n")
            if r.gaps:
                lines.append("\n**差距**:\n")
                for g in r.gaps:
                    lines.append(f"- ⚠️ {g}\n")
            lines.append("")

        return "".join(lines)
