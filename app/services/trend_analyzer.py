"""趋势分析服务 - 从榜单数据中提取趋势洞察"""

import json
from collections import Counter
from app.crawlers.base import NovelItem
from app.database import get_db
from app.services.recommender import PRESET_TAGS, _TAG_SYNONYMS


_EXTRA_KEYWORDS = {
    "trope": {
        "系统流": {"系统", "面板", "属性", "任务", "签到", "抽奖"},
        "无敌流": {"无敌", "碾压", "秒杀", "最强", "至尊", "称霸", "横推", "镇压"},
        "种田流": {"种田", "建设", "经营", "发展", "领地", "基建"},
        "凡人流": {"凡人", "普通人", "平凡", "小人物"},
        "学院流": {"学院", "学校", "入学", "学生"},
        "无限流": {"无限", "副本", "轮回", "游戏", "RPG", "玩家"},
        "穿越重生": {"穿越", "重生", "回到", "转世", "前世", "穿到", "穿成"},
        "废柴逆袭": {"废柴", "逆袭", "崛起", "废物", "觉醒", "翻身"},
        "扮猪吃虎": {"扮猪吃虎", "装弱", "低调", "隐藏实力", "扮猪", "冒充"},
        "退婚流": {"退婚", "离婚", "和离", "休妻", "前任"},
        "赘婿流": {"赘婿", "上门女婿", "入赘"},
        "穿书": {"穿书", "书中", "小说里"},
        "快穿": {"快穿", "任务世界", "万界"},
        "团宠": {"团宠", "全家宠", "万人迷", "供养"},
        "甜宠": {"甜宠", "甜文", "宠溺", "撒糖", "甜蜜", "蜜恋"},
        "虐恋": {"虐", "虐恋", "心碎", "错过", "遗憾"},
        "双强": {"双强", "势均力敌", "强强", "旗鼓相当"},
        "救赎": {"救赎", "治愈", "拯救", "光"},
        "女强": {"女将军", "女帝", "女王", "女尊", "女强", "带刀"},
        "马甲流": {"马甲", "身份", "伪装", "冒充", "假装"},
    },
    "protagonist": {
        "冷酷无情": {"冷酷", "无情", "冷血", "冰冷", "高冷"},
        "搞笑话痨": {"搞笑", "幽默", "沙雕", "话痨", "逗比", "红烧肉"},
        "腹黑心机": {"腹黑", "心机", "算计", "城府"},
        "温润如玉": {"温润", "如玉", "温柔", "儒雅", "君子"},
        "热血少年": {"热血", "少年", "燃", "少年郎"},
        "老谋深算": {"老谋深算", "老狐狸", "谋略", "智谋"},
        "女扮男装": {"女扮男装", "女扮", "男装"},
        "大佬伪装萌新": {"大佬", "伪装", "萌新", "扮弱", "扮猪"},
        "社恐": {"社恐", "内向", "孤僻", "社交恐惧"},
        "毒舌": {"毒舌", "嘴毒", "毒蛇", "嘴贱"},
        "天才型": {"天才", "天赋", "妖孽", "绝世", "鬼才"},
        "努力型": {"努力", "刻苦", "勤奋", "苦修"},
        "隐忍复仇": {"隐忍", "复仇", "报仇", "忍辱", "卧薪尝胆"},
        "佛系躺平": {"佛系", "躺平", "咸鱼", "摆烂", "摸鱼"},
        "疯批美人": {"疯批", "病娇", "黑化", "癫", "疯子", "美人"},
    },
    "plot": {
        "复仇": {"复仇", "报仇", "报复", "血仇"},
        "探案推理": {"探案", "推理", "破案", "刑侦", "悬疑", "侦探"},
        "权谋宫斗": {"权谋", "宫斗", "朝堂", "政治", "夺嫡", "皇位"},
        "宅斗": {"宅斗", "嫡庶", "后宅", "内宅"},
        "商战": {"商战", "经商", "商业", "首富"},
        "升级打怪": {"升级", "打怪", "练级", "突破", "修炼", "进化"},
        "争霸天下": {"争霸", "天下", "称帝", "一统", "霸业"},
        "星际冒险": {"星际", "宇宙", "太空", "星球", "飞船"},
        "校园日常": {"校园", "高中", "大学", "同学", "高考"},
        "职场": {"职场", "公司", "总裁", "老板", "打工"},
        "末日生存": {"末日", "末世", "丧尸", "废土", "生存"},
        "副本挑战": {"副本", "挑战", "关卡", "通关", "试炼"},
        "寻宝探险": {"寻宝", "探险", "秘境", "遗迹", "宝藏"},
        "师徒": {"师徒", "师父", "师尊", "徒弟", "拜师"},
        "兄弟情义": {"兄弟", "义气", "袍泽", "战友"},
    },
    "mood": {
        "轻松搞笑": {"轻松", "搞笑", "日常", "欢乐", "沙雕", "欢脱"},
        "热血燃向": {"热血", "燃", "战斗", "激燃", "战", "斗"},
        "暗黑压抑": {"暗黑", "黑暗", "压抑", "阴郁", "克苏鲁", "诡异", "恐怖"},
        "温馨治愈": {"温馨", "治愈", "暖心", "温暖", "甜"},
        "悬疑烧脑": {"悬疑", "烧脑", "推理", "诡秘", "谜"},
        "史诗宏大": {"史诗", "宏大", "恢弘", "磅礴", "天下"},
        "细腻文艺": {"细腻", "文艺", "唯美", "诗意"},
        "沙雕欢乐": {"沙雕", "欢乐", "搞笑", "逗", "吐槽"},
        "虐心催泪": {"虐心", "催泪", "感动", "泪目", "心痛"},
        "爽快节奏": {"爽", "爽文", "节奏快", "打脸", "碾压"},
    },
}


def extract_features(items: list[NovelItem]) -> dict:
    """从榜单数据中提取人设/梗/套路/剧情/氛围的流行度"""
    dimensions = {
        "trope": Counter(),
        "protagonist": Counter(),
        "plot": Counter(),
        "mood": Counter(),
    }

    for item in items:
        text = item.title + " " + item.description + " " + " ".join(item.tags) + " " + item.category
        for dim_key, counter in dimensions.items():
            extra = _EXTRA_KEYWORDS.get(dim_key, {})
            for label in PRESET_TAGS.get(dim_key, {}).get("items", []):
                syns = extra.get(label, _TAG_SYNONYMS.get(label, {label}))
                if any(s in text for s in syns):
                    counter[label] += 1
            for label, kws in extra.items():
                if label not in [l for l in PRESET_TAGS.get(dim_key, {}).get("items", [])]:
                    if any(s in text for s in kws):
                        counter[label] += 1

    return {
        "hot_tropes": [{"name": k, "count": v} for k, v in dimensions["trope"].most_common(10)],
        "hot_protagonists": [{"name": k, "count": v} for k, v in dimensions["protagonist"].most_common(10)],
        "hot_plots": [{"name": k, "count": v} for k, v in dimensions["plot"].most_common(10)],
        "hot_moods": [{"name": k, "count": v} for k, v in dimensions["mood"].most_common(10)],
    }


async def analyze_trends(items: list[NovelItem]) -> dict:
    """从一批榜单数据中分析趋势"""
    categories = Counter()
    all_tags = Counter()
    authors = Counter()
    word_counts = []

    common_tag_keywords = [
        "修仙", "玄幻", "都市", "穿越", "重生", "系统", "无敌", "升级",
        "热血", "搞笑", "甜宠", "虐恋", "权谋", "宫斗", "探案", "悬疑",
        "末世", "科幻", "校园", "种田", "快穿", "无限流", "女强", "团宠",
        "双强", "救赎", "复仇", "师徒", "星际", "古代", "现代", "仙侠",
        "武侠", "奇幻", "游戏", "历史", "军事", "竞技", "言情", "纯爱",
        "百合", "耽美", "爽文", "日常", "治愈", "暗黑", "恐怖", "灵异",
    ]

    for item in items:
        if item.category:
            categories[item.category] += 1
        for tag in item.tags:
            all_tags[tag] += 1
        if not item.tags:
            text = item.title + " " + item.description + " " + item.category
            for kw in common_tag_keywords:
                if kw in text:
                    all_tags[kw] += 1
        if item.author:
            authors[item.author] += 1
        if item.word_count > 0:
            word_counts.append(item.word_count)

    avg_word_count = int(sum(word_counts) / len(word_counts)) if word_counts else 0

    features = extract_features(items)

    result = {
        "total_books": len(items),
        "category_distribution": [
            {"name": k, "count": v} for k, v in categories.most_common(10)
        ],
        "hot_tags": [
            {"name": k, "count": v} for k, v in all_tags.most_common(20)
        ],
        "prolific_authors": [
            {"name": k, "count": v} for k, v in authors.most_common(10)
        ],
        "avg_word_count": avg_word_count,
        "word_count_range": {
            "min": min(word_counts) if word_counts else 0,
            "max": max(word_counts) if word_counts else 0,
        },
    }
    result.update(features)
    result["insights"] = _generate_insights(categories, all_tags, avg_word_count, features)
    return result


def _generate_insights(
    categories: Counter, tags: Counter, avg_wc: int, features: dict,
) -> list[str]:
    insights = []
    if categories:
        top_cat = categories.most_common(1)[0]
        insights.append(f"当前最热门的类型是「{top_cat[0]}」，占比 {top_cat[1]} 部作品上榜")
    if tags:
        top_tags = [t[0] for t in tags.most_common(5)]
        insights.append(f"热门标签趋势：{'、'.join(top_tags)}")
    if avg_wc > 0:
        if avg_wc >= 10000:
            insights.append(f"上榜作品平均字数约 {avg_wc / 10000:.0f} 万字")
        else:
            insights.append(f"上榜作品平均字数约 {avg_wc} 字")

    hot_tropes = features.get("hot_tropes", [])
    if hot_tropes:
        top3 = [f"「{t['name']}」({t['count']}部)" for t in hot_tropes[:3]]
        insights.append(f"最流行的套路/梗：{'、'.join(top3)}")

    hot_protags = features.get("hot_protagonists", [])
    if hot_protags:
        top3 = [f"「{p['name']}」({p['count']}部)" for p in hot_protags[:3]]
        insights.append(f"最热门的主角人设：{'、'.join(top3)}")

    hot_moods = features.get("hot_moods", [])
    if hot_moods:
        top2 = [f"「{m['name']}」" for m in hot_moods[:2]]
        insights.append(f"主流氛围风格偏向：{'、'.join(top2)}")

    return insights


def _has_garbled_text(text: str) -> bool:
    """检测文本是否包含乱码（替换字符或大量不可打印字符）"""
    if not text:
        return False
    if "\ufffd" in text:
        return True
    non_printable = sum(1 for c in text if ord(c) > 127 and not ('\u4e00' <= c <= '\u9fff')
                        and not ('\u3000' <= c <= '\u303f') and not ('\uff00' <= c <= '\uffef')
                        and not ('\u2000' <= c <= '\u206f') and not ('\u3400' <= c <= '\u4dbf'))
    return non_printable > len(text) * 0.3 if len(text) > 2 else False


async def save_ranking_to_db(source: str, rank_type: str, items: list[NovelItem]):
    async with get_db() as db:
        for item in items:
            if _has_garbled_text(item.title) or _has_garbled_text(item.category):
                continue
            await db.execute(
                """INSERT INTO rankings (source, rank_type, title, author, category, tags,
                   description, score, word_count, rank_position, url)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(source, title, author, date(crawled_at))
                   DO UPDATE SET
                       rank_type = excluded.rank_type,
                       category = excluded.category,
                       tags = excluded.tags,
                       description = excluded.description,
                       score = MAX(excluded.score, rankings.score),
                       word_count = excluded.word_count,
                       rank_position = excluded.rank_position,
                       url = excluded.url""",
                (source, rank_type, item.title, item.author, item.category,
                 json.dumps(item.tags, ensure_ascii=False), item.description,
                 item.score, item.word_count, item.rank_position, item.url),
            )
        await db.commit()


async def get_historical_trends(source: str = "", days: int = 30) -> list[dict]:
    async with get_db() as db:
        query = """
            SELECT date(crawled_at) as date, category, COUNT(*) as count
            FROM rankings
            WHERE crawled_at >= datetime('now', ?)
              AND category IS NOT NULL AND category != ''
              AND length(category) <= 10
        """
        params: list = [f"-{days} days"]
        if source:
            query += " AND source = ?"
            params.append(source)
        query += " GROUP BY date(crawled_at), category ORDER BY date DESC"

        cursor = await db.execute(query, params)
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]
