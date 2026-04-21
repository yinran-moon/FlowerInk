"""番茄小说榜单爬取 - 从 __INITIAL_STATE__ 内嵌 JSON 提取数据"""

import re
import json
import httpx
from app.crawlers.base import BaseCrawler, NovelItem, CrawlResult


class FanqieCrawler(BaseCrawler):
    source_name = "番茄小说"

    RANK_URLS = {
        "hot": "https://fanqienovel.com/rank/1_0",
        "new": "https://fanqienovel.com/rank/0_0_1",
        "finish": "https://fanqienovel.com/rank/0_0_2",
        "female": "https://fanqienovel.com/rank/2_0",
    }

    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    def available_rank_types(self) -> list[dict]:
        return [
            {"key": "hot", "label": "热门榜(男)"},
            {"key": "female", "label": "热门榜(女)"},
            {"key": "new", "label": "新书榜"},
            {"key": "finish", "label": "完结榜"},
        ]

    async def fetch_ranking(self, rank_type: str = "hot") -> CrawlResult:
        url = self.RANK_URLS.get(rank_type, self.RANK_URLS["hot"])
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=15) as client:
                resp = await client.get(url, headers=self.HEADERS)
                resp.raise_for_status()
                html = resp.text
        except Exception:
            return CrawlResult(items=self._get_demo_data(rank_type), is_demo=True)

        items = self._parse_initial_state(html)
        if items:
            return CrawlResult(items=items)

        return CrawlResult(items=self._get_demo_data(rank_type), is_demo=True)

    def _parse_initial_state(self, html: str) -> list[NovelItem]:
        """从页面内嵌的 window.__INITIAL_STATE__ JSON 中提取榜单数据"""
        m = re.search(
            r'window\.__INITIAL_STATE__\s*=\s*(\{.*?\})\s*;?\s*\n',
            html, re.DOTALL,
        )
        if not m:
            return []

        raw = m.group(1)
        raw = re.sub(r':undefined\b', ':null', raw)
        raw = re.sub(r',undefined\b', ',null', raw)

        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return []

        book_list = data.get("rank", {}).get("book_list")
        if not book_list or not isinstance(book_list, list):
            return []

        # 从 rankCategoryTypeList 构建 id->name 类型映射
        cat_map = {}
        cat_types = data.get("rank", {}).get("rankCategoryTypeList", {})
        for gender_cats in cat_types.values():
            if isinstance(gender_cats, list):
                for c in gender_cats:
                    cat_map[str(c.get("id", ""))] = c.get("name", "")

        items: list[NovelItem] = []
        for idx, book in enumerate(book_list[:30], 1):
            name = book.get("bookName") or book.get("book_name") or f"作品{idx}"
            author = book.get("author", "")
            abstract = book.get("abstract", "")
            word_count = int(book.get("wordNumber", 0) or 0)
            category = book.get("category", "") or book.get("categoryName", "")
            if not category:
                cat_id = str(book.get("categoryId", ""))
                category = cat_map.get(cat_id, "")
            book_id = book.get("bookId", "")
            book_url = f"https://fanqienovel.com/page/{book_id}" if book_id else ""

            tags_raw = book.get("tags") or book.get("tag") or ""
            if isinstance(tags_raw, str):
                tags = [t.strip() for t in tags_raw.replace("，", ",").split(",") if t.strip()]
            elif isinstance(tags_raw, list):
                tags = tags_raw
            else:
                tags = []

            items.append(NovelItem(
                title=name,
                author=author,
                category=category,
                tags=tags,
                description=abstract,
                word_count=word_count,
                rank_position=idx,
                url=book_url,
            ))

        return items

    def _get_demo_data(self, rank_type: str) -> list[NovelItem]:
        """番茄小说演示数据"""
        demo_books = [
            ("我有一座恐怖屋", "我会修空调", "悬疑", ["恐怖", "探险", "直播"], "恐怖屋主播的日常冒险", 9.1, 4200000),
            ("从红月开始", "黑山老鬼", "科幻", ["末世", "异能", "红月"], "红月降临，世界异变", 8.7, 3100000),
            ("我在精神病院学斩神", "三九音域", "都市", ["异能", "精神病院", "斩神"], "精神病院里的超凡之路", 9.3, 2800000),
            ("家父汉高祖", "历史系之狼", "历史", ["穿越", "汉朝", "权谋"], "穿越成刘邦的儿子", 8.9, 1900000),
            ("术师手册", "听日", "奇幻", ["术师", "冒险", "升级"], "术师的成长之路", 8.5, 2400000),
            ("灵境行者", "卖报小郎君", "都市", ["灵境", "异能", "冒险"], "灵境世界的行者", 9.0, 3500000),
            ("我不是戏神", "铁马飞桥", "都市", ["演技", "娱乐圈", "系统"], "影帝之路从配角开始", 8.3, 2600000),
            ("全民游戏：从丧尸末日开始挂机", "木易生", "游戏", ["末日", "挂机", "升级"], "丧尸末日的挂机玩家", 8.0, 3200000),
            ("我的弟子都是大反派", "打眼", "仙侠", ["师徒", "反派", "无敌"], "弟子全是大反派怎么办", 8.6, 5100000),
            ("深海余烬", "远瞳", "奇幻", ["蒸汽朋克", "深海", "冒险"], "深海之下的蒸汽文明", 9.2, 2700000),
            ("赤心巡天", "情何以甚", "仙侠", ["修仙", "热血", "天才"], "少年巡天，赤心不改", 8.8, 3800000),
            ("过河卒", "莫问江湖", "仙侠", ["棋道", "修仙", "布局"], "以棋入道，步步为营", 8.4, 2300000),
            ("明克街13号", "纯洁滴小龙", "悬疑", ["都市", "诡异", "暗黑"], "明克街上的诡异日常", 9.0, 2100000),
            ("长夜余火", "远瞳", "科幻", ["废土", "冒险", "末世"], "漫长黑夜后的余火", 8.9, 3300000),
            ("不科学御兽", "轻泉流响", "奇幻", ["御兽", "不科学", "搞笑"], "用不科学的方式御兽", 8.2, 4000000),
            ("我的属性修行人生", "莫入江湖", "都市", ["属性", "修行", "升级"], "属性面板修行之路", 7.9, 3600000),
            ("道诡异仙", "狐尾的笔", "仙侠", ["诡异", "修仙", "克苏鲁"], "诡异世界的修仙者", 9.4, 3500000),
            ("择日飞升", "宅猪", "仙侠", ["飞升", "修仙", "热血"], "择日飞升，问道长生", 8.1, 4500000),
            ("星空职业者", "烟火成城", "科幻", ["星际", "职业", "冒险"], "星空中的职业冒险家", 7.8, 2900000),
            ("诸天一道", "小白红了", "玄幻", ["诸天", "穿越", "无敌"], "穿越诸天万界", 7.6, 5800000),
        ]
        items = []
        for idx, (title, author, cat, tags, desc, score, wc) in enumerate(demo_books[:20], 1):
            items.append(NovelItem(
                title=title, author=author, category=cat, tags=tags,
                description=desc, score=score, word_count=wc, rank_position=idx,
            ))
        return items
