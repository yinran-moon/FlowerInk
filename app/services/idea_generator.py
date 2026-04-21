"""灵感生成服务 - 基于趋势数据生成结构化创作方案"""

import json
from typing import AsyncGenerator
from openai import AsyncOpenAI
from app.config import get_openai_api_key, get_openai_base_url, get_openai_model

VALID_STYLES = [
    "通俗流畅", "文艺细腻", "硬核写实", "幽默诙谐",
    "古风典雅", "暗黑压抑", "热血燃向", "悬疑烧脑",
]


async def generate_ideas(
    analysis_data: dict,
    source_name: str = "",
) -> AsyncGenerator[str, None]:
    """基于趋势分析数据，流式生成 3 个结构化创作方案。

    流式输出原始文本片段，调用方负责拼接和解析最终 JSON。
    """
    hot_genres = [c["name"] for c in analysis_data.get("category_distribution", [])[:5]]
    hot_tags = [t["name"] for t in analysis_data.get("hot_tags", [])[:10]]

    styles_str = "、".join(VALID_STYLES)

    prompt = f"""你是一位资深网文策划编辑。根据以下热门趋势数据，生成3个有潜力且彼此差异化的小说创意方案。

当前热门类型：{hot_genres}
流行标签：{hot_tags}
数据来源：{source_name or "综合平台"}

请严格按以下 JSON 格式返回，不要输出任何多余解释，只输出一个 JSON 数组：
[
  {{
    "title": "建议的书名",
    "genre": "推荐类型（从热门类型中选或自拟）",
    "tags": "标签组合，逗号分隔",
    "protagonist": "主角人设描述（50字内）",
    "world_setting": "世界观/背景设定（50字内）",
    "key_plots": "核心梗/卖点/关键剧情点（50字内）",
    "outline": "100字以内的故事梗概",
    "style": "推荐文笔风格（从以下8种中选一个：{styles_str}）"
  }}
]

要求：
1. 3个方案的类型、人设、梗不要雷同，体现差异化
2. 要贴合当前热门趋势，但不能是已有热门书的简单复制
3. 每个方案要有明确的卖点和读者吸引力"""

    api_key = get_openai_api_key()
    if not api_key:
        yield '[{"error": "未配置 API Key，请在 .env 中设置 OPENAI_API_KEY"}]'
        return

    client = AsyncOpenAI(api_key=api_key, base_url=get_openai_base_url())

    stream = await client.chat.completions.create(
        model=get_openai_model(),
        messages=[
            {"role": "system", "content": "你是专业的网文策划编辑，擅长根据市场趋势设计有潜力的小说创意。只输出 JSON，不加任何额外文字。"},
            {"role": "user", "content": prompt},
        ],
        stream=True,
        temperature=0.9,
        max_tokens=3000,
    )

    async for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content
        else:
            yield ""


def merge_cross_platform_analysis(all_results: dict) -> dict:
    """将多平台分析数据合并为一份综合数据，供灵感生成使用。"""
    from collections import Counter

    category_counter = Counter()
    tag_counter = Counter()

    for key, platform in all_results.items():
        analysis = platform.get("analysis", {})
        for cat in analysis.get("category_distribution", []):
            category_counter[cat["name"]] += cat["count"]
        for tag in analysis.get("hot_tags", []):
            tag_counter[tag["name"]] += tag["count"]

    return {
        "category_distribution": [
            {"name": k, "count": v} for k, v in category_counter.most_common(10)
        ],
        "hot_tags": [
            {"name": k, "count": v} for k, v in tag_counter.most_common(15)
        ],
    }
