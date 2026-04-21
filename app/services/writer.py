"""AI写作模块 - 支持多种文笔风格的小说写作"""

import json
from typing import AsyncGenerator
from openai import AsyncOpenAI
from app.config import get_openai_api_key, get_openai_base_url, get_openai_model
from app.database import get_db

WRITING_STYLES = {
    "通俗流畅": {
        "label": "通俗流畅",
        "description": "语言平实易懂，节奏明快，适合大众阅读",
        "prompt": "请使用通俗流畅的文笔进行写作。语言要平实易懂、节奏明快，避免过于文艺的修辞，让读者能轻松愉快地阅读。对话要自然生动，叙事要干净利落。",
    },
    "文艺细腻": {
        "label": "文艺细腻",
        "description": "注重意境描写，语言优美，情感细腻",
        "prompt": "请使用文艺细腻的文笔进行写作。注重意境和氛围的营造，善用比喻、通感等修辞手法，语言优美而不矫揉造作。细致描写人物的心理活动和情感变化，让文字有诗意和画面感。",
    },
    "硬核写实": {
        "label": "硬核写实",
        "description": "注重逻辑和细节，设定严谨，描写扎实",
        "prompt": "请使用硬核写实的文笔进行写作。注重逻辑的严密性和细节的真实感，设定要有理有据。战斗场景要有力量感和层次感，技术描写要专业可信。避免夸张的形容和不合理的巧合。",
    },
    "幽默诙谐": {
        "label": "幽默诙谐",
        "description": "语言风趣，善用梗和吐槽，轻松搞笑",
        "prompt": "请使用幽默诙谐的文笔进行写作。语言要风趣幽默，善用反差、吐槽、自嘲等手法制造笑点。对话要机智有趣，叙事中穿插轻松的调侃。但幽默不能影响剧情推进，要做到笑中有料。",
    },
    "古风典雅": {
        "label": "古风典雅",
        "description": "半文半白，有古典韵味，意境悠远",
        "prompt": "请使用古风典雅的文笔进行写作。语言可以适度使用文言词汇和句式，营造古典韵味。描写要有中国古典文学的意境美，人物对话可以半文半白。善用典故和诗词意象，但不要晦涩难懂。",
    },
    "暗黑压抑": {
        "label": "暗黑压抑",
        "description": "氛围阴郁，心理描写深入，充满张力",
        "prompt": "请使用暗黑压抑的文笔进行写作。营造阴郁紧张的氛围，善用环境描写烘托情绪。深入刻画人物内心的挣扎和阴暗面，叙事节奏要有压迫感。文字要有力量和张力，让读者感受到窒息般的紧迫。",
    },
    "热血燃向": {
        "label": "热血燃向",
        "description": "节奏紧凑，战斗激烈，情绪高昂",
        "prompt": "请使用热血燃向的文笔进行写作。节奏要紧凑有力，战斗场景要激烈震撼。善用短句增强冲击力，在关键时刻制造情绪爆发点。人物要有鲜明的信念和不屈的精神，让读者热血沸腾。",
    },
    "悬疑烧脑": {
        "label": "悬疑烧脑",
        "description": "伏笔精妙，逻辑缜密，层层推进",
        "prompt": "请使用悬疑烧脑的文笔进行写作。善于设置悬念和伏笔，信息要有节奏地释放。叙事视角可以有意制造信息差，让读者跟随主角一起推理。逻辑要缜密，线索要合理，结局要出人意料又在情理之中。",
    },
}

NARRATION_VIEWS = {
    "第一人称": "使用第一人称（我）进行叙述，让读者通过主角的眼睛体验故事，感受更加沉浸和亲密。内心独白要自然真实，视角受限于主角的认知范围。",
    "第三人称": "使用第三人称（他/她）进行叙述，保持客观而有温度的视角。可以适度展现主角的内心世界，但主要通过行为和对话来塑造人物。",
    "上帝视角": "使用全知全能的上帝视角进行叙述，可以自由切换不同角色的视角，展示各方人物的心理和行为。善用全知视角制造信息差和戏剧张力。",
}

GENRE_TEMPLATES = {
    "玄幻": "这是一个玄幻世界的故事，有修炼体系、宗门势力、天材地宝等设定。",
    "仙侠": "这是一个仙侠世界的故事，有修仙体系、仙门、法宝飞剑等设定。",
    "科幻": "这是一个科幻背景的故事，有先进科技、星际文明、人工智能等设定。",
    "都市": "这是一个现代都市背景的故事，发生在当代社会环境中。",
    "奇幻": "这是一个奇幻世界的故事，有魔法、种族、冒险等西方奇幻设定。",
    "历史": "这是一个历史背景的故事，需要尊重基本历史框架，人物言行符合时代特征。",
    "悬疑": "这是一个悬疑推理故事，需要精心设计谜题和线索。",
    "游戏": "这是一个游戏世界的故事，有等级、技能、副本等游戏化设定。",
    "武侠": "这是一个武侠世界的故事，有江湖门派、武功秘籍、侠义精神。",
    "末世": "这是一个末世背景的故事，文明崩塌后的生存与重建。",
}


def get_available_styles() -> list[dict]:
    return [
        {"key": k, "label": v["label"], "description": v["description"]}
        for k, v in WRITING_STYLES.items()
    ]


def get_available_genres() -> list[dict]:
    return [{"key": k, "label": k} for k in GENRE_TEMPLATES]


def _build_system_prompt(style: str, genre: str, narration: str = "第三人称") -> str:
    style_info = WRITING_STYLES.get(style, WRITING_STYLES["通俗流畅"])
    genre_info = GENRE_TEMPLATES.get(genre, "")
    narration_info = NARRATION_VIEWS.get(narration, NARRATION_VIEWS["第三人称"])

    return f"""你是一位专业的网络小说作家，擅长各种类型和风格的创作。

## 写作风格要求
{style_info['prompt']}

## 叙事视角
{narration_info}

## 类型背景
{genre_info}

## 写作规范
1. 严格按照用户提供的大纲进行创作，不要偏离主线
2. 每个场景要有生动的描写，包括环境、动作、对话和心理活动
3. 人物对话要符合角色性格，有辨识度
4. 章节之间要有合理的过渡和衔接
5. 适当设置悬念和伏笔，增强可读性
6. 输出纯正文内容，不要加写作说明或元评论
7. 每章字数在2000-4000字之间"""


def _build_user_prompt(
    outline: str = "",
    protagonist: str = "",
    world_setting: str = "",
    key_plots: str = "",
    chapter_info: str = "",
    previous_context: str = "",
) -> str:
    parts = []
    if protagonist:
        parts.append(f"## 主角人设\n{protagonist}")
    if world_setting:
        parts.append(f"## 世界观/背景\n{world_setting}")
    if key_plots:
        parts.append(f"## 关键梗/剧情点\n{key_plots}")
    if outline:
        parts.append(f"## 故事大纲\n{outline}")
    if chapter_info:
        parts.append(f"## 本章要求\n{chapter_info}")
    if previous_context:
        parts.append(f"## 前文内容（保持连贯）\n{previous_context[-2000:]}")
    parts.append("请根据以上信息开始创作，直接输出正文内容：")
    return "\n\n".join(parts)


async def generate_chapter(
    outline: str = "",
    style: str = "通俗流畅",
    genre: str = "",
    narration: str = "第三人称",
    chapter_info: str = "",
    previous_context: str = "",
    protagonist: str = "",
    world_setting: str = "",
    key_plots: str = "",
    temperature: float = 0.85,
    max_tokens: int = 4096,
) -> AsyncGenerator[str, None]:
    """流式生成章节内容"""
    api_key = get_openai_api_key()
    if not api_key:
        yield "[错误] 未配置 API Key，请在 .env 文件中设置 OPENAI_API_KEY"
        return

    client = AsyncOpenAI(api_key=api_key, base_url=get_openai_base_url())

    system_prompt = _build_system_prompt(style, genre, narration)
    user_content = _build_user_prompt(
        outline=outline,
        protagonist=protagonist,
        world_setting=world_setting,
        key_plots=key_plots,
        chapter_info=chapter_info,
        previous_context=previous_context,
    )

    temp = max(0.0, min(2.0, temperature))
    tokens = max(256, min(16384, max_tokens))

    stream = await client.chat.completions.create(
        model=get_openai_model(),
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        stream=True,
        temperature=temp,
        max_tokens=tokens,
    )

    async for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content


async def save_writing_project(
    title: str,
    outline: str,
    style: str,
    genre: str,
    content: str = "",
    protagonist: str = "",
    world_setting: str = "",
    key_plots: str = "",
) -> int:
    async with get_db() as db:
        cursor = await db.execute(
            """INSERT INTO writing_projects
               (title, outline, protagonist, world_setting, key_plots, style, genre, generated_content)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (title, outline, protagonist, world_setting, key_plots, style, genre, content),
        )
        await db.commit()
        return cursor.lastrowid


async def update_writing_project(project_id: int, content: str):
    async with get_db() as db:
        await db.execute(
            "UPDATE writing_projects SET generated_content = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (content, project_id),
        )
        await db.commit()


async def append_writing_project(project_id: int, new_content: str):
    """追加内容到已有项目"""
    async with get_db() as db:
        await db.execute(
            "UPDATE writing_projects SET generated_content = generated_content || ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (new_content, project_id),
        )
        await db.commit()


async def get_writing_projects() -> list[dict]:
    async with get_db() as db:
        cursor = await db.execute(
            "SELECT * FROM writing_projects ORDER BY updated_at DESC"
        )
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_writing_project(project_id: int) -> dict | None:
    async with get_db() as db:
        cursor = await db.execute(
            "SELECT * FROM writing_projects WHERE id = ?", (project_id,)
        )
        row = await cursor.fetchone()
    return dict(row) if row else None
