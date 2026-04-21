"""晋江文学城榜单爬取 - 手机版金榜"""

import asyncio
import logging
import re
import httpx
from bs4 import BeautifulSoup
from app.crawlers.base import BaseCrawler, NovelItem, CrawlResult

logger = logging.getLogger(__name__)

SUBCATEGORY_TO_MAJOR = {
    "古代言情": "言情", "现代言情": "言情", "幻想现言": "言情",
    "古代穿越": "言情", "奇幻言情": "言情", "未来游戏悬疑": "言情",
    "现代都市纯爱": "纯爱", "现代幻想纯爱": "纯爱",
    "古代纯爱": "纯爱", "未来幻想纯爱": "纯爱",
    "衍生纯爱": "衍生", "衍生言情": "衍生",
    "二次元言情": "衍生", "衍生无CP": "衍生",
    "百合": "百合", "无cp": "无CP", "无CP": "无CP",
    "原创轻小说": "原创轻小说",
}


class JjwxcCrawler(BaseCrawler):
    source_name = "晋江文学城"

    GOLD_URLS = {
        "yq": "https://m.jjwxc.net/ranks/vipgold/yq",
        "noyq": "https://m.jjwxc.net/ranks/vipgold/noyq",
        "ys": "https://m.jjwxc.net/ranks/vipgold/ys",
        "yc": "https://m.jjwxc.net/ranks/vipgold/yc",
    }

    HEADERS = {
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                       "AppleWebKit/605.1.15 (KHTML, like Gecko) "
                       "Version/17.0 Mobile/15E148 Safari/604.1",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate",
    }

    def available_rank_types(self) -> list[dict]:
        return [
            {"key": "all", "label": "全站综合（言情+纯爱+衍生）"},
            {"key": "yq", "label": "言情"},
            {"key": "noyq", "label": "纯爱"},
            {"key": "ys", "label": "衍生"},
            {"key": "yc", "label": "原创（跨类综合）"},
        ]

    async def fetch_ranking(self, rank_type: str = "all") -> CrawlResult:
        if rank_type == "all":
            return await self._fetch_all_gold()
        elif rank_type in self.GOLD_URLS:
            return await self._fetch_gold(rank_type)
        else:
            return await self._fetch_gold("yq")

    async def _fetch_html(self, url: str) -> str | None:
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=20) as client:
                resp = await client.get(url, headers=self.HEADERS)
                resp.raise_for_status()
                raw = resp.content
                for enc in ("gb18030", "gbk", "utf-8"):
                    try:
                        text = raw.decode(enc)
                        if "\ufffd" not in text[:2000]:
                            return text
                    except (UnicodeDecodeError, LookupError):
                        continue
                return raw.decode("gb18030", errors="replace")
        except Exception as e:
            logger.warning("晋江爬取失败(%s): %s: %s", url, type(e).__name__, e)
            return None

    async def _fetch_gold(self, key: str) -> CrawlResult:
        """爬取单个金榜页面"""
        url = self.GOLD_URLS.get(key)
        if not url:
            return CrawlResult(items=self._get_demo_data(), is_demo=True)
        html = await self._fetch_html(url)
        if not html:
            return CrawlResult(items=self._get_demo_data(), is_demo=True)
        items = self._parse_gold_page(html, key)
        if not items:
            logger.warning("晋江金榜解析为空(%s)，HTML长度=%d", key, len(html))
            return CrawlResult(items=self._get_demo_data(), is_demo=True)
        return CrawlResult(items=items)

    async def _fetch_all_gold(self) -> CrawlResult:
        """并行爬取言情+纯爱+衍生三个金榜，合并去重"""
        keys = ["yq", "noyq", "ys"]
        urls = [self.GOLD_URLS[k] for k in keys]
        htmls = await asyncio.gather(
            *(self._fetch_html(u) for u in urls),
            return_exceptions=True,
        )
        all_items: list[NovelItem] = []
        for key, html in zip(keys, htmls):
            if isinstance(html, str) and html:
                all_items.extend(self._parse_gold_page(html, key))

        if not all_items:
            return CrawlResult(items=self._get_demo_data(), is_demo=True)

        merged = self._deduplicate(all_items)
        for idx, item in enumerate(merged, 1):
            item.rank_position = idx
        return CrawlResult(items=merged)

    GOLD_KEY_TO_MAJOR = {"yq": "言情", "noyq": "纯爱", "ys": "衍生", "yc": "原创"}

    def _parse_gold_page(self, html: str, rank_key: str = "") -> list[NovelItem]:
        """解析金榜页面：每行格式 [[细分类别]](link) [书名](link)"""
        soup = BeautifulSoup(html, "lxml")
        items: list[NovelItem] = []
        seen_titles = set()
        fallback_major = self.GOLD_KEY_TO_MAJOR.get(rank_key, "")

        list_items = soup.find_all("li")
        for li in list_items:
            links = li.find_all("a", href=re.compile(r"/book2/\d+"))
            if not links:
                continue

            category = ""
            title = ""
            book_href = ""

            if len(links) >= 2:
                cat_text = links[0].get_text(strip=True)
                cat_match = re.match(r'[\[【](.+?)[\]】]', cat_text)
                category = cat_match.group(1) if cat_match else cat_text.strip("[]【】")
                title = links[1].get_text(strip=True)
                book_href = links[1].get("href", "")
            elif len(links) == 1:
                title = links[0].get_text(strip=True)
                book_href = links[0].get("href", "")

            title = re.sub(r'^[《\s]+|[》\s]+$', '', title)
            if not title or len(title) < 2 or title in seen_titles:
                continue
            seen_titles.add(title)

            if book_href and not book_href.startswith("http"):
                book_href = "https://m.jjwxc.net" + book_href

            if not category and fallback_major:
                category = fallback_major
            major = SUBCATEGORY_TO_MAJOR.get(category, category if category in ("言情", "纯爱", "衍生", "原创", "百合", "无CP") else "")

            items.append(NovelItem(
                title=title,
                category=category,
                tags=self._build_tags(title, category, major),
                url=book_href,
                rank_position=len(items) + 1,
            ))

        if not items:
            all_links = soup.find_all("a", href=re.compile(r"/book2/\d+"))
            for link in all_links:
                title = link.get_text(strip=True)
                cat_match = re.match(r'[\[【](.+?)[\]】]', title)
                if cat_match:
                    continue
                title = re.sub(r'^[《\s]+|[》\s]+$', '', title)
                if not title or len(title) < 2 or title in seen_titles:
                    continue
                seen_titles.add(title)
                href = link.get("href", "")
                if href and not href.startswith("http"):
                    href = "https://m.jjwxc.net" + href
                items.append(NovelItem(
                    title=title,
                    category=fallback_major,
                    tags=self._infer_tags_from_title(title),
                    url=href,
                    rank_position=len(items) + 1,
                ))

        return items

    def _build_tags(self, title: str, subcategory: str, major: str) -> list[str]:
        """综合书名推断 + 细分类别 + 大类构建标签列表"""
        tags = self._infer_tags_from_title(title)
        if subcategory and subcategory not in tags:
            tags.insert(0, subcategory)
        if major and major not in tags:
            tags.insert(0, major)
        return list(dict.fromkeys(tags))

    def _infer_tags_from_title(self, title: str) -> list[str]:
        tags = []
        tag_keywords = {
            "穿书": "穿书", "穿越": "穿越", "快穿": "快穿", "重生": "重生",
            "末世": "末世", "末日": "末世", "星际": "星际", "修仙": "仙侠修真",
            "修真": "仙侠修真", "仙侠": "仙侠修真", "种田": "种田文",
            "囤货": "末世求生", "求生": "末世求生", "基建": "基建",
            "系统": "系统", "无限": "无限流", "游戏": "游戏",
            "校园": "校园", "都市": "都市", "古代": "古代",
            "宫廷": "宫廷侯爵", "皇帝": "宫廷侯爵", "太子": "宫廷侯爵",
            "侯爵": "宫廷侯爵", "王爷": "宫廷侯爵",
            "omega": "ABO", "alpha": "ABO", "abo": "ABO", "ABO": "ABO",
            "甜": "甜文", "虐": "虐文", "爽": "爽文",
            "电竞": "电竞", "娱乐圈": "娱乐圈", "豪门": "豪门世家",
            "年代": "年代文", "六零": "年代文", "七零": "年代文",
            "八零": "年代文", "九零": "年代文", "五零": "年代文",
            "足球": "体育竞技", "F1": "体育竞技", "赛车": "体育竞技",
            "综英美": "衍生同人", "综武侠": "衍生同人",
            "daddy": "年下", "Daddy": "年下",
            "师尊": "师徒", "师兄": "师徒", "师弟": "师徒",
            "破镜重圆": "破镜重圆", "先婚后爱": "先婚后爱",
            "万人迷": "万人迷", "团宠": "团宠",
            "刑侦": "悬疑推理", "探案": "悬疑推理", "悬疑": "悬疑推理",
            "恐怖": "灵异神怪", "灵异": "灵异神怪", "鬼": "灵异神怪",
            "丧尸": "末世", "僵尸": "灵异神怪",
            "幼崽": "幼崽养成", "崽": "幼崽养成",
            "猫": "萌宠", "狗": "萌宠", "兽": "兽世",
            "香江": "香港背景", "港台": "香港背景",
            "清穿": "清穿", "红楼": "红楼",
        }
        for keyword, tag in tag_keywords.items():
            if keyword in title and tag not in tags:
                tags.append(tag)

        bracket_match = re.findall(r'[\[【\(（]([^\]】\)）]+)[\]】\)）]', title)
        for bm in bracket_match:
            bm = bm.strip()
            if 2 <= len(bm) <= 8 and bm not in tags:
                tags.append(bm)

        return tags

    @staticmethod
    def _deduplicate(items: list[NovelItem]) -> list[NovelItem]:
        seen: dict[str, NovelItem] = {}
        for item in items:
            if item.title not in seen:
                seen[item.title] = item
        return list(seen.values())

    @staticmethod
    def get_major_category(subcategory: str) -> str:
        return SUBCATEGORY_TO_MAJOR.get(subcategory, subcategory)

    def _get_demo_data(self) -> list[NovelItem]:
        demo_books = [
            ("谁也不能阻止我躺平", "", "古代言情", ["古代言情", "言情"], 0, 0),
            ("北宋姜姑娘的摆摊日常", "", "古代穿越", ["古代穿越", "言情", "种田文"], 0, 0),
            ("修真界第一营销咖", "", "古代纯爱", ["古代纯爱", "纯爱", "仙侠修真"], 0, 0),
            ("全A反派家的唯一omega幼崽", "", "现代幻想纯爱", ["现代幻想纯爱", "纯爱", "ABO"], 0, 0),
            ("人生浪费宝典", "", "现代幻想纯爱", ["现代幻想纯爱", "纯爱"], 0, 0),
            ("女大带着拼夕夕苟在六零年代", "", "幻想现言", ["幻想现言", "言情", "年代文"], 0, 0),
            ("末日安全屋囤货求生", "", "未来游戏悬疑", ["未来游戏悬疑", "言情", "末世求生"], 0, 0),
            ("太子千秋万载", "", "古代纯爱", ["古代纯爱", "纯爱", "宫廷侯爵"], 0, 0),
            ("夺嫡，但对手是秦皇汉武", "", "衍生言情", ["衍生言情", "衍生", "宫廷侯爵"], 0, 0),
            ("海岛求生：生活玩家种田囤货", "", "未来幻想纯爱", ["未来幻想纯爱", "纯爱", "末世求生"], 0, 0),
            ("群狼环伺", "", "现代言情", ["现代言情", "言情"], 0, 0),
            ("难为鸾帐恩", "", "古代言情", ["古代言情", "言情"], 0, 0),
            ("林娘子市井生活", "", "古代穿越", ["古代穿越", "言情", "种田文"], 0, 0),
            ("暴君听到了我的心声", "", "古代穿越", ["古代穿越", "言情", "穿书"], 0, 0),
            ("名分", "", "现代言情", ["现代言情", "言情"], 0, 0),
            ("综英美没人能阻止我移民哥谭", "", "衍生纯爱", ["衍生纯爱", "衍生", "衍生同人"], 0, 0),
            ("在木叶被迫营业成玩狗坏女人", "", "二次元言情", ["二次元言情", "衍生"], 0, 0),
            ("成为火之国大名", "", "衍生纯爱", ["衍生纯爱", "衍生"], 0, 0),
            ("我的恋爱模拟大有问题", "", "百合", ["百合"], 0, 0),
            ("极品怎么成神豪了", "", "无CP", ["无CP", "快穿"], 0, 0),
        ]
        items = []
        for idx, (title, author, cat, tags, score, wc) in enumerate(demo_books, 1):
            items.append(NovelItem(
                title=title, author=author, category=cat, tags=tags,
                score=score, word_count=wc, rank_position=idx,
            ))
        return items
