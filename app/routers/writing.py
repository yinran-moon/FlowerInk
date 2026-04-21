"""AI写作 API"""

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from openai import AsyncOpenAI
from app.services.writer import (
    get_available_styles, get_available_genres,
    generate_chapter,
    save_writing_project, update_writing_project, append_writing_project,
    get_writing_projects, get_writing_project,
)
from app.crawlers.zongheng import ZonghengCrawler
from app.crawlers.jjwxc import JjwxcCrawler
from app.services.trend_analyzer import analyze_trends, save_ranking_to_db
from app.config import get_openai_api_key, get_openai_base_url, get_openai_model

CRAWLERS = {
    "zongheng": ZonghengCrawler(),
    "jjwxc": JjwxcCrawler(),
}

router = APIRouter(prefix="/api/writing", tags=["writing"])


class WriteRequest(BaseModel):
    title: str = "未命名作品"
    outline: str = ""
    protagonist: str = ""
    world_setting: str = ""
    key_plots: str = ""
    style: str = "通俗流畅"
    genre: str = ""
    narration: str = "第三人称"
    chapter_info: str = ""
    temperature: float = 0.85
    max_tokens: int = 4096


class ContinueRequest(BaseModel):
    project_id: int
    narration: str = "第三人称"
    chapter_info: str = ""
    temperature: float = 0.85
    max_tokens: int = 4096


@router.get("/styles")
async def list_styles():
    return get_available_styles()


@router.get("/genres")
async def list_genres():
    return get_available_genres()


@router.post("/generate")
async def generate_writing(req: WriteRequest):
    if not get_openai_api_key():
        raise HTTPException(status_code=400, detail="未配置 API Key，请在 .env 文件中设置 OPENAI_API_KEY")

    has_input = (
        req.outline.strip()
        or req.protagonist.strip()
        or req.key_plots.strip()
        or req.world_setting.strip()
    )
    if not has_input:
        raise HTTPException(status_code=400, detail="请至少填写大纲、主角人设、世界观或关键梗中的一项")

    project_id = await save_writing_project(
        title=req.title, outline=req.outline, style=req.style, genre=req.genre,
        protagonist=req.protagonist, world_setting=req.world_setting, key_plots=req.key_plots,
    )

    async def stream():
        full_content = []
        async for chunk in generate_chapter(
            outline=req.outline,
            style=req.style,
            genre=req.genre,
            narration=req.narration,
            protagonist=req.protagonist,
            world_setting=req.world_setting,
            key_plots=req.key_plots,
            temperature=req.temperature,
            max_tokens=req.max_tokens,
        ):
            full_content.append(chunk)
            yield f"data: {chunk}\n\n"
        content = "".join(full_content)
        await update_writing_project(project_id, content)
        yield f"event: done\ndata: {project_id}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.post("/generate-chapter")
async def continue_writing(req: ContinueRequest):
    """分章续写 - 基于已有项目内容续写下一章"""
    if not get_openai_api_key():
        raise HTTPException(status_code=400, detail="未配置 API Key，请在 .env 文件中设置 OPENAI_API_KEY")

    project = await get_writing_project(req.project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    async def stream():
        new_parts = []
        async for chunk in generate_chapter(
            outline=project.get("outline", ""),
            style=project.get("style", "通俗流畅"),
            genre=project.get("genre", ""),
            narration=req.narration,
            chapter_info=req.chapter_info,
            previous_context=project.get("generated_content", ""),
            protagonist=project.get("protagonist", ""),
            world_setting=project.get("world_setting", ""),
            key_plots=project.get("key_plots", ""),
            temperature=req.temperature,
            max_tokens=req.max_tokens,
        ):
            new_parts.append(chunk)
            yield f"data: {chunk}\n\n"
        new_content = "\n\n" + "".join(new_parts)
        await append_writing_project(req.project_id, new_content)
        yield f"event: done\ndata: {req.project_id}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.get("/projects")
async def list_projects():
    return await get_writing_projects()


@router.get("/projects/{project_id}")
async def get_project(project_id: int):
    project = await get_writing_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


class TrendSuggestionRequest(BaseModel):
    sources: list[str] = ["zongheng", "jjwxc"]


@router.post("/trend-suggestion")
async def trend_suggestion(req: TrendSuggestionRequest):
    """基于选定平台趋势数据，AI 生成结构化创作建议（SSE 流式）"""
    api_key = get_openai_api_key()
    if not api_key:
        raise HTTPException(status_code=400, detail="未配置 API Key")

    from collections import Counter
    category_counter = Counter()
    tag_counter = Counter()
    trope_names = []
    protag_names = []
    mood_names = []
    platform_names = []

    for key in req.sources:
        crawler = CRAWLERS.get(key)
        if not crawler:
            continue
        platform_names.append(crawler.source_name)
        result = await crawler.fetch_ranking(crawler.available_rank_types()[0]["key"])
        await save_ranking_to_db(crawler.source_name, "hot", result.items)
        analysis = await analyze_trends(result.items)
        for cat in analysis.get("category_distribution", []):
            category_counter[cat["name"]] += cat["count"]
        for tag in analysis.get("hot_tags", []):
            tag_counter[tag["name"]] += tag["count"]
        for t in analysis.get("hot_tropes", []):
            if t["name"] not in trope_names:
                trope_names.append(t["name"])
        for p in analysis.get("hot_protagonists", []):
            if p["name"] not in protag_names:
                protag_names.append(p["name"])
        for m in analysis.get("hot_moods", []):
            if m["name"] not in mood_names:
                mood_names.append(m["name"])

    top_genres = [k for k, _ in category_counter.most_common(5)]
    top_tags = [k for k, _ in tag_counter.most_common(10)]

    prompt = f"""你是资深网文策划编辑。根据以下多平台综合趋势数据，生成1个有市场潜力的小说创意方案。

数据来源：{'/'.join(platform_names)}
热门类型：{top_genres}
流行标签：{top_tags}
热门套路/梗：{trope_names[:8]}
热门人设：{protag_names[:8]}
氛围风格：{mood_names[:6]}

请严格按以下 JSON 格式返回，不要输出任何多余文字，只输出一个 JSON 对象：
{{
  "title": "建议的书名",
  "genre": "推荐类型（从热门类型中选）",
  "protagonist": "主角人设描述（80字内，要具体有特色）",
  "world_setting": "世界观/背景设定（80字内，要有画面感）",
  "key_plots": "核心卖点和关键剧情点（80字内）",
  "outline": "150字以内的故事梗概，分3段描述开端-发展-高潮",
  "style": "推荐文笔风格（从以下8种中选：通俗流畅、文艺细腻、硬核写实、幽默诙谐、古风典雅、暗黑压抑、热血燃向、悬疑烧脑）"
}}

要求：
1. 人设要有鲜明特征和反差感，不要笼统
2. 世界观要具体，有独特设定
3. 核心梗要明确，体现差异化卖点
4. 梗概要有故事性，不是元素罗列"""

    client = AsyncOpenAI(api_key=api_key, base_url=get_openai_base_url())

    async def stream():
        import time
        last_heartbeat = time.time()
        s = await client.chat.completions.create(
            model=get_openai_model(),
            messages=[
                {"role": "system", "content": "你是专业的网文策划编辑。只输出 JSON，不加任何额外文字。不要用 markdown 代码块包裹。"},
                {"role": "user", "content": prompt},
            ],
            stream=True,
            temperature=0.9,
            max_tokens=2000,
        )
        async for chunk in s:
            if chunk.choices and chunk.choices[0].delta.content:
                text = chunk.choices[0].delta.content.replace("\n", " ")
                yield f"data: {text}\n\n"
            else:
                now = time.time()
                if now - last_heartbeat >= 3:
                    yield ": heartbeat\n\n"
                    last_heartbeat = now
        yield "event: done\ndata: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
