"""趋势分析 API"""

from collections import Counter
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from app.crawlers.zongheng import ZonghengCrawler
from app.crawlers.jjwxc import JjwxcCrawler, SUBCATEGORY_TO_MAJOR
from app.services.trend_analyzer import analyze_trends, save_ranking_to_db, get_historical_trends
from app.services.idea_generator import generate_ideas, merge_cross_platform_analysis
from app.config import get_openai_api_key, get_openai_base_url, get_openai_model

router = APIRouter(prefix="/api/trends", tags=["trends"])

CRAWLERS = {
    "zongheng": ZonghengCrawler(),
    "jjwxc": JjwxcCrawler(),
}


@router.get("/sources")
async def list_sources():
    return [
        {"key": k, "name": c.source_name, "rank_types": c.available_rank_types()}
        for k, c in CRAWLERS.items()
    ]


@router.get("/ranking/{source}")
async def get_ranking(source: str, rank_type: str = "hot"):
    crawler = CRAWLERS.get(source)
    if not crawler:
        raise HTTPException(status_code=404, detail="未知数据源")
    result = await crawler.fetch_ranking(rank_type)
    await save_ranking_to_db(crawler.source_name, rank_type, result.items)
    return {
        "source": crawler.source_name,
        "rank_type": rank_type,
        "items": [vars(i) for i in result.items],
        "is_demo": result.is_demo,
    }


@router.get("/analyze/{source}")
async def analyze(source: str, rank_type: str = "hot"):
    crawler = CRAWLERS.get(source)
    if not crawler:
        raise HTTPException(status_code=404, detail="未知数据源")
    result = await crawler.fetch_ranking(rank_type)
    await save_ranking_to_db(crawler.source_name, rank_type, result.items)
    analysis = await analyze_trends(result.items)
    return {
        "source": crawler.source_name,
        "rank_type": rank_type,
        "analysis": analysis,
        "is_demo": result.is_demo,
    }


@router.get("/compare")
async def compare_all():
    """跨平台对比分析 - 各平台使用最佳排行榜类型"""
    default_rank = {"zongheng": "month_ticket", "jjwxc": "all"}
    results = {}
    for key, crawler in CRAWLERS.items():
        rt = default_rank.get(key, crawler.available_rank_types()[0]["key"])
        result = await crawler.fetch_ranking(rt)
        await save_ranking_to_db(crawler.source_name, rt, result.items)
        analysis = await analyze_trends(result.items)
        results[key] = {
            "name": crawler.source_name,
            "analysis": analysis,
            "top5": [vars(i) for i in result.items[:5]],
            "is_demo": result.is_demo,
        }
    return results


@router.get("/jjwxc-deep")
async def jjwxc_deep_analysis(rank_type: str = "all"):
    """晋江深度分析：全站概览 + 各大类拆分"""
    crawler: JjwxcCrawler = CRAWLERS["jjwxc"]

    result = await crawler.fetch_ranking(rank_type)
    all_items = result.items
    await save_ranking_to_db(crawler.source_name, rank_type, all_items)

    overall = await analyze_trends(all_items)

    major_groups: dict[str, list] = {}
    for item in all_items:
        major = SUBCATEGORY_TO_MAJOR.get(item.category, item.category) or "其他"
        major_groups.setdefault(major, []).append(item)

    major_breakdown = {}
    for major, items in sorted(major_groups.items(), key=lambda x: -len(x[1])):
        sub_counter = Counter(it.category for it in items if it.category)
        analysis = await analyze_trends(items)
        major_breakdown[major] = {
            "count": len(items),
            "subcategories": [{"name": k, "count": v} for k, v in sub_counter.most_common(10)],
            "analysis": analysis,
        }

    return {
        "source": crawler.source_name,
        "rank_type": rank_type,
        "is_demo": result.is_demo,
        "overall": overall,
        "major_breakdown": major_breakdown,
        "total_raw": len(all_items),
    }


class JjTrendRequest(BaseModel):
    overall_tags: list[str] = []
    overall_tropes: list[str] = []
    overall_protagonists: list[str] = []
    overall_moods: list[str] = []
    major_summary: dict[str, dict] = {}


@router.post("/jjwxc-ai-trend")
async def jjwxc_ai_trend(req: JjTrendRequest):
    """AI 趋势分析 - 基于晋江深度分析数据生成趋势洞察（SSE 流式）"""
    api_key = get_openai_api_key()
    if not api_key:
        raise HTTPException(status_code=400, detail="未配置 API Key")

    major_lines = []
    for name, info in req.major_summary.items():
        tags = info.get("tags", [])
        tropes = info.get("tropes", [])
        subs = info.get("subcategories", [])
        major_lines.append(
            f"- {name}（{info.get('count', 0)}部）：小类={subs}，标签={tags}，套路={tropes}"
        )

    prompt = f"""你是一位资深晋江文学城市场分析师。以下是当前晋江金榜的数据摘要：

全站热门标签：{req.overall_tags}
全站热门套路/梗：{req.overall_tropes}
全站热门人设：{req.overall_protagonists}
全站氛围风格：{req.overall_moods}

各大类详情：
{chr(10).join(major_lines)}

请基于以上数据，分析当前晋江文学城的**市场趋势和现象变化**。要求：
1. 给出 4-6 条深度趋势洞察
2. 每条要描述一个具体的**现象变化**，例如"XX题材正在兴起"、"XX类型的读者偏好从A转向B"、"XX和XX的融合成为新热点"
3. 结合你对晋江历史趋势的了解，判断哪些是新兴趋势、哪些是持续热门、哪些可能在降温
4. 最后给出 1-2 条对创作者的建议
5. 语言生动专业，每条 40-80 字
6. 用编号列表格式输出"""

    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=api_key, base_url=get_openai_base_url())

    async def stream():
        s = await client.chat.completions.create(
            model=get_openai_model(),
            messages=[
                {"role": "system", "content": "你是晋江文学城资深市场分析师，熟悉网文行业趋势变化。直接输出分析，不加开场白。"},
                {"role": "user", "content": prompt},
            ],
            stream=True,
            temperature=0.8,
            max_tokens=2000,
        )
        async for chunk in s:
            if chunk.choices and chunk.choices[0].delta.content:
                yield f"data: {chunk.choices[0].delta.content}\n\n"
        yield "event: done\ndata: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.get("/history")
async def history(source: str = "", days: int = 30):
    """历史趋势数据"""
    data = await get_historical_trends(source=source, days=days)
    return {"history": data}


class IdeaRequest(BaseModel):
    source: str = ""
    rank_type: str = "hot"


@router.post("/generate-idea")
async def generate_idea(req: IdeaRequest):
    """基于单平台趋势数据生成创作灵感（SSE 流式）"""
    if not get_openai_api_key():
        raise HTTPException(status_code=400, detail="未配置 API Key，请在 .env 文件中设置 OPENAI_API_KEY")

    crawler = CRAWLERS.get(req.source)
    if not crawler:
        raise HTTPException(status_code=404, detail="未知数据源")

    result = await crawler.fetch_ranking(req.rank_type)
    await save_ranking_to_db(crawler.source_name, req.rank_type, result.items)
    analysis = await analyze_trends(result.items)

    async def stream():
        import time
        last_hb = time.time()
        async for chunk in generate_ideas(analysis, crawler.source_name):
            if chunk:
                yield f"data: {chunk.replace(chr(10), ' ')}\n\n"
            else:
                now = time.time()
                if now - last_hb >= 3:
                    yield ": heartbeat\n\n"
                    last_hb = now
        yield "event: done\ndata: ok\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.post("/generate-idea-cross")
async def generate_idea_cross():
    """基于多平台综合趋势数据生成创作灵感（SSE 流式）"""
    if not get_openai_api_key():
        raise HTTPException(status_code=400, detail="未配置 API Key，请在 .env 文件中设置 OPENAI_API_KEY")

    all_results = {}
    for key, crawler in CRAWLERS.items():
        result = await crawler.fetch_ranking("hot")
        await save_ranking_to_db(crawler.source_name, "hot", result.items)
        analysis = await analyze_trends(result.items)
        all_results[key] = {"name": crawler.source_name, "analysis": analysis}

    merged = merge_cross_platform_analysis(all_results)
    platform_names = "/".join(r["name"] for r in all_results.values())

    async def stream():
        import time
        last_hb = time.time()
        async for chunk in generate_ideas(merged, f"{platform_names} 综合"):
            if chunk:
                yield f"data: {chunk.replace(chr(10), ' ')}\n\n"
            else:
                now = time.time()
                if now - last_hb >= 3:
                    yield ": heartbeat\n\n"
                    last_hb = now
        yield "event: done\ndata: ok\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


class AIFeaturesRequest(BaseModel):
    source: str = ""
    rank_type: str = "hot"


@router.post("/ai-features")
async def ai_features(req: AIFeaturesRequest):
    """AI 智能分析 - 基于榜单书籍数据，由 AI 提取各维度 TOP10 特征"""
    api_key = get_openai_api_key()
    if not api_key:
        raise HTTPException(status_code=400, detail="未配置 API Key")

    crawler = CRAWLERS.get(req.source)
    if not crawler:
        raise HTTPException(status_code=404, detail="未知数据源")

    result = await crawler.fetch_ranking(req.rank_type)
    books_text = "\n".join(
        f"《{it.title}》 类型:{it.category} 标签:{','.join(it.tags) if it.tags else '无'} 简介:{it.description[:120] if it.description else '无'}"
        for it in result.items[:40]
    )

    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=api_key, base_url=get_openai_base_url())

    prompt = f"""你是一位资深网文市场分析师。以下是 {crawler.source_name} 平台榜单上的作品列表：

{books_text}

请根据这些作品的标题、类型、标签和简介，分析并提取以下 5 个维度各 **恰好 10 个** 最具代表性的条目（按热度从高到低排列）。
如果原始数据不足 10 个，请根据你对网文市场的了解合理补充。

严格按以下 JSON 格式返回，不要添加任何其他文字、不要用 markdown 代码块包裹：
{{"hot_tags":[{{"name":"标签名","count":数量}},...], "hot_tropes":[{{"name":"套路名","count":数量}},...], "hot_protagonists":[{{"name":"人设名","count":数量}},...], "hot_plots":[{{"name":"剧情要素","count":数量}},...], "hot_moods":[{{"name":"氛围风格","count":数量}},...] }}

注意：count 表示在榜单中出现/相关的作品数量，请根据实际数据合理估算。"""

    import json as _json

    resp = await client.chat.completions.create(
        model=get_openai_model(),
        messages=[
            {"role": "system", "content": "你是专业的网文市场分析师。只输出纯 JSON，不加任何额外文字和代码块标记。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.7,
        max_tokens=2000,
    )

    raw = resp.choices[0].message.content or ""
    import re
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    try:
        data = _json.loads(raw)
    except _json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            data = _json.loads(match.group())
        else:
            raise HTTPException(status_code=500, detail="AI 返回格式异常，请重试")

    for key in ["hot_tags", "hot_tropes", "hot_protagonists", "hot_plots", "hot_moods"]:
        items = data.get(key, [])
        data[key] = [{"name": it["name"], "count": it.get("count", 1)} for it in items[:10]]

    return data


class InsightRequest(BaseModel):
    source: str = ""
    rank_type: str = "hot"


@router.post("/ai-insight")
async def ai_insight(req: InsightRequest):
    """AI 增强洞察 - 用 AI 生成深度趋势分析（SSE 流式）"""
    api_key = get_openai_api_key()
    if not api_key:
        raise HTTPException(status_code=400, detail="未配置 API Key，请在 .env 文件中设置 OPENAI_API_KEY")

    crawler = CRAWLERS.get(req.source)
    if not crawler:
        raise HTTPException(status_code=404, detail="未知数据源")

    result = await crawler.fetch_ranking(req.rank_type)
    analysis = await analyze_trends(result.items)

    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=api_key, base_url=get_openai_base_url())

    cats = [c["name"] for c in analysis.get("category_distribution", [])[:8]]
    tags = [t["name"] for t in analysis.get("hot_tags", [])[:10]]
    tropes = [t["name"] for t in analysis.get("hot_tropes", [])[:8]]
    protags = [p["name"] for p in analysis.get("hot_protagonists", [])[:8]]
    moods = [m["name"] for m in analysis.get("hot_moods", [])[:6]]

    prompt = f"""你是一位资深网文市场分析师。根据以下 {crawler.source_name} 平台的榜单趋势数据，给出 6-8 条深度市场洞察。

数据摘要：
- 上榜作品数：{analysis.get('total_books', 0)}
- 平均字数：{analysis.get('avg_word_count', 0)}
- 热门类型分布：{cats}
- 流行标签：{tags}
- 热门套路/梗：{tropes}
- 热门人设：{protags}
- 氛围风格：{moods}

要求：
1. 不要简单复述数据，要给出有深度的分析和判断
2. 包含市场趋势预测、创作建议、蓝海机会等
3. 语言精炼，每条 30-60 字
4. 用编号列表格式输出，如 "1. ..."
"""

    async def stream():
        s = await client.chat.completions.create(
            model=get_openai_model(),
            messages=[
                {"role": "system", "content": "你是专业的网文市场分析师，擅长从数据中发现趋势和机会。直接输出分析，不加开场白。"},
                {"role": "user", "content": prompt},
            ],
            stream=True,
            temperature=0.8,
            max_tokens=1500,
        )
        async for chunk in s:
            if chunk.choices and chunk.choices[0].delta.content:
                yield f"data: {chunk.choices[0].delta.content}\n\n"
        yield "event: done\ndata: ok\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
