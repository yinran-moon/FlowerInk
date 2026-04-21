"""个性化推荐引擎 - 基于偏好关键词、主角人设、剧情偏好等多维度进行推荐"""

import json
import re
import unicodedata
from openai import AsyncOpenAI
from app.database import get_db
from app.config import get_openai_api_key, get_openai_base_url, get_openai_model


_TITLE_NOISE_RE = re.compile(
    r"[\s\u3000"
    r"\u300a\u300b"       # 《》
    r"\u3010\u3011"       # 【】
    r"\[\]()（）"
    r"\u300c\u300d"       # 「」
    r"\u300e\u300f"       # 『』
    r"\u201c\u201d"       # ""
    r"\u2018\u2019"       # ''
    r"\u00b7\u30fb"       # ·・
    r"\u002d\u2014_"      # -—_
    r"]"
)


def _normalize_title(title: str) -> str:
    """归一化书名：去除空白、标点、特殊符号，统一全角半角"""
    title = unicodedata.normalize("NFKC", title)
    title = _TITLE_NOISE_RE.sub("", title)
    return title.strip().lower()

# ============================================================
# 预设偏好标签库 —— 前端展示用，用户可勾选也可自由输入
# ============================================================

PRESET_TAGS = {
    "genre": {
        "label": "题材类型",
        "items": [
            "玄幻", "仙侠", "科幻", "都市", "奇幻", "历史", "悬疑",
            "武侠", "游戏", "末世", "言情", "纯爱", "百合", "轻小说",
        ],
    },
    "trope": {
        "label": "流派套路",
        "items": [
            "系统流", "无敌流", "种田流", "凡人流", "学院流", "无限流",
            "穿越重生", "废柴逆袭", "扮猪吃虎", "退婚流", "赘婿流",
            "穿书", "快穿", "团宠", "甜宠", "虐恋", "双强", "救赎",
        ],
    },
    "protagonist": {
        "label": "主角人设",
        "items": [
            "冷酷无情", "搞笑话痨", "腹黑心机", "温润如玉", "热血少年",
            "老谋深算", "女扮男装", "大佬伪装萌新", "社恐", "毒舌",
            "天才型", "努力型", "隐忍复仇", "佛系躺平", "疯批美人",
        ],
    },
    "plot": {
        "label": "剧情偏好",
        "items": [
            "复仇", "探案推理", "权谋宫斗", "宅斗", "商战",
            "升级打怪", "争霸天下", "星际冒险", "校园日常", "职场",
            "末日生存", "副本挑战", "寻宝探险", "师徒", "兄弟情义",
        ],
    },
    "mood": {
        "label": "氛围风格",
        "items": [
            "轻松搞笑", "热血燃向", "暗黑压抑", "温馨治愈", "悬疑烧脑",
            "史诗宏大", "细腻文艺", "沙雕欢乐", "虐心催泪", "爽快节奏",
        ],
    },
}


def get_preset_tags() -> dict:
    return PRESET_TAGS


async def extract_taste_from_book(title_query: str) -> dict | None:
    """根据书名从数据库中查找书籍，提取其类型和标签作为偏好建议。

    匹配策略（按优先级）：
    1. SQL LIKE 模糊匹配原始输入
    2. 归一化后逐行比较（处理标点、空格、全角半角差异）
    """
    normalized_query = _normalize_title(title_query)
    rows = []

    async with get_db() as db:
        cursor = await db.execute(
            """SELECT title, author, category, tags, description,
                      MAX(score) as score
               FROM rankings
               WHERE title LIKE ?
               GROUP BY title, author
               ORDER BY MAX(score) DESC
               LIMIT 10""",
            (f"%{title_query}%",),
        )
        rows = [dict(r) for r in await cursor.fetchall()]

        if not rows and normalized_query:
            cursor = await db.execute(
                """SELECT title, author, category, tags, description,
                          MAX(score) as score
                   FROM rankings
                   GROUP BY title, author
                   ORDER BY MAX(score) DESC"""
            )
            all_rows = await cursor.fetchall()
            for r in all_rows:
                if normalized_query in _normalize_title(r["title"] or ""):
                    rows.append(dict(r))
                    if len(rows) >= 10:
                        break

    if not rows:
        return None

    exact_matches = [r for r in rows if _normalize_title(r["title"] or "") == normalized_query]
    candidates = exact_matches if exact_matches else rows

    def _richness(row: dict) -> int:
        """评估一条记录的信息丰富度"""
        s = 0
        if row.get("author"):
            s += 2
        try:
            t = json.loads(row.get("tags", "[]")) if isinstance(row.get("tags"), str) else (row.get("tags") or [])
        except (json.JSONDecodeError, TypeError):
            t = []
        s += len(t)
        if row.get("category") and row["category"] not in ("原创",):
            s += 1
        if row.get("description"):
            s += 1
        return s

    candidates.sort(key=_richness, reverse=True)
    best = candidates[0]

    genre_set = set(PRESET_TAGS["genre"]["items"])
    trope_set = set(PRESET_TAGS["trope"]["items"])
    protag_set = set(PRESET_TAGS["protagonist"]["items"])
    plot_set = set(PRESET_TAGS["plot"]["items"])
    mood_set = set(PRESET_TAGS["mood"]["items"])

    extracted = {
        "title": best["title"],
        "author": best.get("author", ""),
        "genres": [],
        "tropes": [],
        "protagonists": [],
        "plots": [],
        "moods": [],
        "custom_keywords": [],
    }

    all_tags: list[str] = []
    all_categories: list[str] = []
    for row in candidates:
        cat = row.get("category", "")
        if cat and cat not in all_categories:
            all_categories.append(cat)
        try:
            t = json.loads(row.get("tags", "[]")) if isinstance(row.get("tags"), str) else (row.get("tags") or [])
        except (json.JSONDecodeError, TypeError):
            t = []
        for tag in t:
            if tag and tag not in all_tags:
                all_tags.append(tag)

    for cat in all_categories:
        if cat in genre_set:
            if cat not in extracted["genres"]:
                extracted["genres"].append(cat)
        elif cat not in ("原创",) and cat not in extracted["custom_keywords"]:
            extracted["custom_keywords"].append(cat)

    for tag in all_tags:
        if tag in genre_set:
            if tag not in extracted["genres"]:
                extracted["genres"].append(tag)
        elif tag in trope_set:
            if tag not in extracted["tropes"]:
                extracted["tropes"].append(tag)
        elif tag in protag_set:
            if tag not in extracted["protagonists"]:
                extracted["protagonists"].append(tag)
        elif tag in plot_set:
            if tag not in extracted["plots"]:
                extracted["plots"].append(tag)
        elif tag in mood_set:
            if tag not in extracted["moods"]:
                extracted["moods"].append(tag)
        else:
            if tag and tag not in ("原创",) and tag not in extracted["custom_keywords"]:
                extracted["custom_keywords"].append(tag)

    extracted["candidates"] = [{"title": c["title"], "author": c.get("author", "")} for c in rows[:5]]

    return extracted


async def analyze_external_book(title: str, author: str = "") -> dict:
    """用 LLM 分析数据库外的书籍，提取偏好标签并从本地库推荐相似作品。

    返回格式与 extract_taste_from_book 一致，额外包含 ai_analysis 和 similar_books。
    """
    api_key = get_openai_api_key()
    if not api_key:
        raise ValueError("未配置 API Key，请在 .env 中设置 OPENAI_API_KEY")

    all_genres = PRESET_TAGS["genre"]["items"]
    all_tropes = PRESET_TAGS["trope"]["items"]
    all_protagonists = PRESET_TAGS["protagonist"]["items"]
    all_plots = PRESET_TAGS["plot"]["items"]
    all_moods = PRESET_TAGS["mood"]["items"]

    book_desc = f"《{title}》" + (f"（作者：{author}）" if author else "")

    prompt = f"""你是一位资深网文/小说分析专家。请分析以下书籍，从预设标签中选择最匹配的标签，并提取关键特征。

书籍：{book_desc}

可选标签（请严格从以下列表中选择，每个维度选 1-3 个最匹配的）：
- 题材类型：{all_genres}
- 流派套路：{all_tropes}
- 主角人设：{all_protagonists}
- 剧情偏好：{all_plots}
- 氛围风格：{all_moods}

请严格按以下 JSON 格式返回，不要输出任何多余文字：
{{
  "genres": ["从题材类型中选"],
  "tropes": ["从流派套路中选"],
  "protagonists": ["从主角人设中选"],
  "plots": ["从剧情偏好中选"],
  "moods": ["从氛围风格中选"],
  "custom_keywords": ["不在上述列表中但能描述这本书特色的关键词，3-5个"],
  "summary": "一句话概括这本书的核心特色和吸引力（30字内）"
}}

如果你不了解这本书，请根据书名推测最可能的类型和风格。"""

    client = AsyncOpenAI(api_key=api_key, base_url=get_openai_base_url())

    response = await client.chat.completions.create(
        model=get_openai_model(),
        messages=[
            {"role": "system", "content": "你是网文/小说分析专家，擅长从书名和作者信息推断作品的类型、风格和特色。只输出 JSON。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.3,
        max_tokens=800,
    )

    raw = response.choices[0].message.content.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    try:
        analysis = json.loads(raw)
    except json.JSONDecodeError:
        analysis = {
            "genres": [], "tropes": [], "protagonists": [],
            "plots": [], "moods": [], "custom_keywords": [],
            "summary": "",
        }

    genre_set = set(all_genres)
    trope_set = set(all_tropes)
    protag_set = set(all_protagonists)
    plot_set = set(all_plots)
    mood_set = set(all_moods)
    analysis["genres"] = [g for g in analysis.get("genres", []) if g in genre_set]
    analysis["tropes"] = [t for t in analysis.get("tropes", []) if t in trope_set]
    analysis["protagonists"] = [p for p in analysis.get("protagonists", []) if p in protag_set]
    analysis["plots"] = [p for p in analysis.get("plots", []) if p in plot_set]
    analysis["moods"] = [m for m in analysis.get("moods", []) if m in mood_set]

    result = {
        "title": title,
        "author": author,
        "genres": analysis.get("genres", []),
        "tropes": analysis.get("tropes", []),
        "protagonists": analysis.get("protagonists", []),
        "plots": analysis.get("plots", []),
        "moods": analysis.get("moods", []),
        "custom_keywords": analysis.get("custom_keywords", []),
        "ai_analysis": True,
        "summary": analysis.get("summary", ""),
    }

    taste_for_match = {
        "genres": result["genres"],
        "tropes": result["tropes"],
        "protagonists": result["protagonists"],
        "plots": result["plots"],
        "moods": result["moods"],
        "custom_keywords": result["custom_keywords"],
    }
    keywords = _expand_keywords(taste_for_match)

    if keywords:
        async with get_db() as db:
            cursor = await db.execute(
                """SELECT title, author, category, tags, description,
                          MAX(score) as score, MAX(word_count) as word_count,
                          url, GROUP_CONCAT(DISTINCT source) as source
                   FROM rankings
                   GROUP BY title, author
                   ORDER BY MAX(crawled_at) DESC"""
            )
            rows = await cursor.fetchall()

        scored: list[tuple[float, dict]] = []
        for row in rows:
            r = dict(row)
            match_score, reasons = _score_book(r, keywords, taste_for_match)
            if match_score > 0.5:
                r["match_score"] = match_score
                r["match_reasons"] = reasons
                scored.append((match_score, r))

        scored.sort(key=lambda x: x[0], reverse=True)
        result["similar_books"] = [item for _, item in scored[:8]]
    else:
        result["similar_books"] = []

    return result


# ============================================================
# 用户偏好存储
# ============================================================

async def save_user_taste(
    user_id: str,
    genres: list[str],
    tropes: list[str],
    protagonists: list[str],
    plots: list[str],
    moods: list[str],
    custom_keywords: list[str],
    free_text: str = "",
) -> int:
    """保存/更新用户的偏好口味"""
    async with get_db() as db:
        await db.execute("DELETE FROM user_taste WHERE user_id = ?", (user_id,))
        cursor = await db.execute(
            """INSERT INTO user_taste
               (user_id, genres, tropes, protagonists, plots, moods, custom_keywords, free_text)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id,
                json.dumps(genres, ensure_ascii=False),
                json.dumps(tropes, ensure_ascii=False),
                json.dumps(protagonists, ensure_ascii=False),
                json.dumps(plots, ensure_ascii=False),
                json.dumps(moods, ensure_ascii=False),
                json.dumps(custom_keywords, ensure_ascii=False),
                free_text,
            ),
        )
        await db.commit()
        return cursor.lastrowid


async def get_user_taste(user_id: str = "default") -> dict | None:
    async with get_db() as db:
        cursor = await db.execute(
            "SELECT * FROM user_taste WHERE user_id = ?", (user_id,)
        )
        row = await cursor.fetchone()
    if not row:
        return None
    r = dict(row)
    for field in ("genres", "tropes", "protagonists", "plots", "moods", "custom_keywords"):
        try:
            r[field] = json.loads(r[field]) if isinstance(r[field], str) else r[field]
        except (json.JSONDecodeError, TypeError):
            r[field] = []
    return r


async def delete_user_taste(user_id: str = "default") -> bool:
    """删除用户的偏好画像数据"""
    async with get_db() as db:
        cursor = await db.execute("DELETE FROM user_taste WHERE user_id = ?", (user_id,))
        await db.commit()
        return cursor.rowcount > 0


# ============================================================
# 推荐匹配引擎
# ============================================================

DIMENSION_WEIGHTS = {
    "genre": 5.0,
    "trope": 3.0,
    "protagonist": 2.5,
    "plot": 2.0,
    "mood": 1.5,
    "keyword": 2.0,
    "book_score": 0.2,
}

DECAY_FACTOR = 0.7

# 标签 → 关联关键词映射，用于模糊匹配榜单数据
_TAG_SYNONYMS: dict[str, set[str]] = {
    "系统流": {"系统", "面板", "属性"},
    "无敌流": {"无敌", "碾压", "秒杀", "打脸"},
    "种田流": {"种田", "建设", "经营", "发展"},
    "凡人流": {"凡人", "普通人", "平凡"},
    "穿越重生": {"穿越", "重生", "回到过去", "转世"},
    "废柴逆袭": {"废柴", "逆袭", "崛起", "废物"},
    "扮猪吃虎": {"扮猪吃虎", "装弱", "低调", "隐藏实力"},
    "无限流": {"无限", "副本", "轮回"},
    "穿书": {"穿书", "书中世界"},
    "快穿": {"快穿", "任务", "世界"},
    "甜宠": {"甜宠", "甜文", "宠溺", "撒糖"},
    "虐恋": {"虐", "虐恋", "BE", "心碎"},
    "双强": {"双强", "势均力敌", "强强"},
    "救赎": {"救赎", "治愈", "拯救"},
    "冷酷无情": {"冷酷", "无情", "冷血", "冰冷"},
    "搞笑话痨": {"搞笑", "幽默", "沙雕", "话痨", "逗比"},
    "腹黑心机": {"腹黑", "心机", "算计", "城府"},
    "热血少年": {"热血", "少年", "燃"},
    "隐忍复仇": {"隐忍", "复仇", "报仇", "忍辱"},
    "疯批美人": {"疯批", "病娇", "黑化", "癫"},
    "复仇": {"复仇", "报仇", "报复"},
    "探案推理": {"探案", "推理", "破案", "刑侦", "悬疑"},
    "权谋宫斗": {"权谋", "宫斗", "朝堂", "政治"},
    "升级打怪": {"升级", "打怪", "练级", "突破"},
    "轻松搞笑": {"轻松", "搞笑", "日常", "欢乐", "沙雕"},
    "热血燃向": {"热血", "燃", "战斗", "激燃"},
    "暗黑压抑": {"暗黑", "黑暗", "压抑", "阴郁", "克苏鲁", "诡异"},
    "温馨治愈": {"温馨", "治愈", "暖心", "温暖"},
    "悬疑烧脑": {"悬疑", "烧脑", "推理", "诡秘"},
    "爽快节奏": {"爽", "爽文", "节奏快", "打脸"},
}


def _expand_keywords(taste: dict) -> set[str]:
    """将用户偏好展开为一组匹配关键词"""
    keywords: set[str] = set()

    for field in ("genres", "tropes", "protagonists", "plots", "moods", "custom_keywords"):
        items = taste.get(field, [])
        for item in items:
            keywords.add(item)
            synonyms = _TAG_SYNONYMS.get(item, set())
            keywords.update(synonyms)

    if taste.get("free_text"):
        for word in taste["free_text"].replace("，", ",").replace("、", ",").split(","):
            w = word.strip()
            if w:
                keywords.add(w)

    return keywords


def _parse_book_fields(book: dict) -> tuple[set[str], str]:
    """解析书籍的标签集合和可搜索文本"""
    book_category = book.get("category", "")
    try:
        book_tags = json.loads(book.get("tags", "[]")) if isinstance(book.get("tags"), str) else (book.get("tags") or [])
    except (json.JSONDecodeError, TypeError):
        book_tags = []
    book_desc = book.get("description", "")
    book_title = book.get("title", "")

    searchable = set(book_tags) | {book_category}
    searchable_text = " ".join(book_tags) + " " + book_category + " " + book_desc + " " + book_title
    return searchable, searchable_text


def _score_book(book: dict, keywords: set[str], taste: dict) -> tuple[float, list[str]]:
    """对一本书打分并生成匹配理由。

    打分规则：
    - 每个维度可匹配多个标签，第 i 个匹配的权重按 base * (DECAY_FACTOR ** i) 递减
    - 各维度的基础权重由 DIMENSION_WEIGHTS 控制
    """
    score = 0.0
    reasons: list[str] = []

    searchable, searchable_text = _parse_book_fields(book)
    book_category = book.get("category", "")

    # --- 题材匹配 ---
    w_genre = DIMENSION_WEIGHTS["genre"]
    user_genres = set(taste.get("genres", []))
    if book_category and book_category in user_genres:
        score += w_genre
        reasons.append(f"匹配你偏好的「{book_category}」题材")

    # --- 关键词匹配（递减权重）---
    w_kw = DIMENSION_WEIGHTS["keyword"]
    matched_kw: list[str] = []
    for kw in keywords:
        if kw in searchable or kw in searchable_text:
            matched_kw.append(kw)
            score += w_kw * (DECAY_FACTOR ** (len(matched_kw) - 1))
    if matched_kw:
        display = matched_kw[:5]
        reasons.append(f"关键词命中：{'、'.join(display)}")

    # --- 流派套路匹配（多匹配递减）---
    w_trope = DIMENSION_WEIGHTS["trope"]
    matched_tropes: list[str] = []
    for trope in taste.get("tropes", []):
        syns = _TAG_SYNONYMS.get(trope, {trope})
        if syns & searchable or any(s in searchable_text for s in syns):
            score += w_trope * (DECAY_FACTOR ** len(matched_tropes))
            matched_tropes.append(trope)
    if matched_tropes:
        reasons.append(f"符合{'、'.join(f'「{t}」' for t in matched_tropes)}套路")

    # --- 主角人设匹配（多匹配递减）---
    w_protag = DIMENSION_WEIGHTS["protagonist"]
    matched_protags: list[str] = []
    for p in taste.get("protagonists", []):
        syns = _TAG_SYNONYMS.get(p, {p})
        if any(s in searchable_text for s in syns):
            score += w_protag * (DECAY_FACTOR ** len(matched_protags))
            matched_protags.append(p)
    if matched_protags:
        reasons.append(f"主角风格接近{'、'.join(f'「{p}」' for p in matched_protags)}")

    # --- 剧情偏好匹配（多匹配递减）---
    w_plot = DIMENSION_WEIGHTS["plot"]
    matched_plots: list[str] = []
    for p in taste.get("plots", []):
        syns = _TAG_SYNONYMS.get(p, {p})
        if syns & searchable or any(s in searchable_text for s in syns):
            score += w_plot * (DECAY_FACTOR ** len(matched_plots))
            matched_plots.append(p)
    if matched_plots:
        reasons.append(f"剧情契合{'、'.join(f'「{p}」' for p in matched_plots)}")

    # --- 氛围匹配（多匹配递减）---
    w_mood = DIMENSION_WEIGHTS["mood"]
    matched_moods: list[str] = []
    for m in taste.get("moods", []):
        syns = _TAG_SYNONYMS.get(m, {m})
        if syns & searchable or any(s in searchable_text for s in syns):
            score += w_mood * (DECAY_FACTOR ** len(matched_moods))
            matched_moods.append(m)
    if matched_moods:
        reasons.append(f"氛围契合{'、'.join(f'「{m}」' for m in matched_moods)}")

    # --- 基础分（评分加成）---
    if book.get("score"):
        score += float(book["score"]) * DIMENSION_WEIGHTS["book_score"]

    return round(score, 2), reasons if reasons else ["综合推荐"]


async def recommend_by_taste(user_id: str = "default", limit: int = 12, exclude_titles: list[str] | None = None) -> list[dict]:
    """基于用户偏好口味从榜单数据中推荐"""
    taste = await get_user_taste(user_id)
    if not taste:
        return await _cold_start_recommend(limit)

    keywords = _expand_keywords(taste)
    if not keywords:
        return await _cold_start_recommend(limit)

    skip = set(t.strip() for t in (exclude_titles or []) if t.strip())
    skip |= set(_normalize_title(t) for t in skip if t)

    async with get_db() as db:
        cursor = await db.execute(
            """SELECT title, author, category, tags, description,
                      MAX(score) as score, MAX(word_count) as word_count,
                      url, GROUP_CONCAT(DISTINCT source) as source
               FROM rankings
               GROUP BY title, author
               ORDER BY MAX(crawled_at) DESC"""
        )
        rows = await cursor.fetchall()

    scored: list[tuple[float, dict]] = []

    for row in rows:
        r = dict(row)
        if r["title"] in skip or _normalize_title(r["title"] or "") in skip:
            continue
        match_score, reasons = _score_book(r, keywords, taste)
        if match_score > 1.0:
            r["match_score"] = match_score
            r["match_reasons"] = reasons
            scored.append((match_score, r))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in scored[:limit]]


async def _cold_start_recommend(limit: int) -> list[dict]:
    """冷启动推荐 — 按类型分层采样，保证多样性"""
    async with get_db() as db:
        cat_cursor = await db.execute(
            """SELECT category, COUNT(*) as cnt
               FROM rankings WHERE category != ''
               GROUP BY category ORDER BY cnt DESC LIMIT 6"""
        )
        top_cats = [row[0] for row in await cat_cursor.fetchall()]

        results: list[dict] = []
        seen: set[str] = set()
        per_cat = max(2, limit // max(len(top_cats), 1))

        for cat in top_cats:
            cursor = await db.execute(
                """SELECT title, author, category, tags, description,
                          MAX(score) as score, MAX(word_count) as word_count,
                          url, GROUP_CONCAT(DISTINCT source) as source
                   FROM rankings WHERE category = ?
                   GROUP BY title, author
                   ORDER BY MAX(score) DESC, MIN(rank_position) ASC
                   LIMIT ?""",
                (cat, per_cat),
            )
            for row in await cursor.fetchall():
                r = dict(row)
                if r["title"] in seen:
                    continue
                seen.add(r["title"])
                r["match_score"] = 0
                r["match_reasons"] = [f"「{cat}」类热门推荐"]
                results.append(r)

        if len(results) < limit:
            cursor = await db.execute(
                """SELECT title, author, category, tags, description,
                          MAX(score) as score, MAX(word_count) as word_count,
                          url, GROUP_CONCAT(DISTINCT source) as source
                   FROM rankings
                   GROUP BY title, author
                   ORDER BY MAX(score) DESC, MIN(rank_position) ASC
                   LIMIT ?""",
                (limit * 2,),
            )
            for row in await cursor.fetchall():
                if len(results) >= limit:
                    break
                r = dict(row)
                if r["title"] in seen:
                    continue
                seen.add(r["title"])
                r["match_score"] = 0
                r["match_reasons"] = ["热门高分推荐"]
                results.append(r)

    return results[:limit]
