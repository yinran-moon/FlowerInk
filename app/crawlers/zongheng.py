"""纵横中文网榜单爬取 - 服务端渲染，结构稳定"""

import logging
import httpx
from bs4 import BeautifulSoup
from app.crawlers.base import BaseCrawler, NovelItem, CrawlResult

logger = logging.getLogger(__name__)


class ZonghengCrawler(BaseCrawler):
    source_name = "纵横中文网"

    RANK_URLS = {
        "month_ticket": "https://book.zongheng.com/rank/details.html?rt=1&d=1",
        "hot_sale": "https://book.zongheng.com/rank/details.html?rt=3&d=1",
        "new": "https://book.zongheng.com/rank/details.html?rt=4&d=1",
        "click": "https://book.zongheng.com/rank/details.html?rt=5&d=1",
        "recommend": "https://book.zongheng.com/rank/details.html?rt=6&d=1",
        "finish": "https://book.zongheng.com/rank/details.html?rt=8&d=1",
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
            {"key": "month_ticket", "label": "月票榜"},
            {"key": "hot_sale", "label": "畅销榜"},
            {"key": "new", "label": "新书榜"},
            {"key": "click", "label": "点击榜"},
            {"key": "recommend", "label": "推荐榜"},
            {"key": "finish", "label": "完结榜"},
        ]

    async def fetch_ranking(self, rank_type: str = "month_ticket") -> CrawlResult:
        url = self.RANK_URLS.get(rank_type, self.RANK_URLS["month_ticket"])
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=15) as client:
                resp = await client.get(url, headers=self.HEADERS)
                resp.raise_for_status()
                html = resp.text
        except Exception as e:
            logger.warning("纵横爬取失败: %s: %s", type(e).__name__, e)
            return CrawlResult(items=self._get_demo_data(rank_type), is_demo=True)

        items = self._parse_html(html)
        if not items:
            logger.warning("纵横解析结果为空，HTML长度=%d", len(html))
            return CrawlResult(items=self._get_demo_data(rank_type), is_demo=True)
        return CrawlResult(items=items)

    def _parse_html(self, html: str) -> list[NovelItem]:
        soup = BeautifulSoup(html, "lxml")
        items: list[NovelItem] = []

        book_blocks = soup.select("div.rank_d_book_intro")
        if not book_blocks:
            return []

        for idx, block in enumerate(book_blocks[:30], 1):
            name_el = block.select_one("div.rank_d_b_name a")
            intro_el = block.select_one("div.rank_d_b_info")

            title = ""
            href = ""
            if name_el:
                title = name_el.get_text(strip=True)
                href = name_el.get("href", "")
            else:
                name_div = block.select_one("div.rank_d_b_name")
                title = name_div.get("title", "") if name_div else f"作品{idx}"

            author = ""
            category = ""
            cate_div = block.select_one("div.rank_d_b_cate")
            if cate_div:
                links = cate_div.select("a")
                if len(links) >= 1:
                    author = links[0].get_text(strip=True)
                if len(links) >= 2:
                    category = links[1].get_text(strip=True)
                if category in ("连载", "完结", "暂停"):
                    if len(links) >= 3:
                        category = links[2].get_text(strip=True)
                    else:
                        category = ""

            description = intro_el.get_text(strip=True) if intro_el else ""

            tag_els = block.select("span.label, span.tag, a.tag")
            tags = [t.get_text(strip=True) for t in tag_els]

            items.append(NovelItem(
                title=title,
                author=author,
                category=category,
                tags=tags,
                description=description,
                rank_position=idx,
                url=href,
            ))

        return items

    def _get_demo_data(self, rank_type: str) -> list[NovelItem]:
        """纵横中文网演示数据"""
        demo_books = [
            ("无敌天命", "青鸾峰上", "玄幻", ["热血", "天命", "无敌"], "谁言天命天注定？我命由我不由天", 9.2, 3500000),
            ("剑来", "烽火戏诸侯", "仙侠", ["剑道", "文青", "深度"], "持剑少年的远游", 9.4, 4500000),
            ("齐天", "风凌天下", "玄幻", ["齐天", "热血", "争霸"], "齐天大圣的传说", 8.8, 2800000),
            ("星辰大道", "庄毕凡", "科幻", ["星辰", "进化", "宇宙"], "踏上星辰大道", 8.5, 3200000),
            ("太荒吞天诀", "铁马飞桥", "玄幻", ["吞天", "修炼", "升级"], "太荒吞天，万道归一", 8.3, 4100000),
            ("天黑请点灯", "蔡晋", "悬疑", ["灵异", "探险", "恐怖"], "天黑之后不要熄灯", 8.7, 2600000),
            ("符皇", "萧瑟朗", "仙侠", ["符道", "修仙", "热血"], "以符为皇，镇压万古", 8.6, 5200000),
            ("最强狂兵", "烈焰滔滔", "都市", ["兵王", "热血", "回归"], "最强兵王回归都市", 8.0, 6800000),
            ("剑道第一仙", "萧瑟朗", "仙侠", ["剑道", "第一仙", "修仙"], "一剑可破万法", 8.9, 4300000),
            ("众仙俯首", "兰帝魅晨", "仙侠", ["无敌", "仙界", "至尊"], "万仙俯首，唯我独尊", 8.1, 3700000),
            ("封疆悍卒", "蛤蟆道人", "历史", ["军旅", "热血", "战争"], "边疆悍卒的传奇", 8.4, 2900000),
            ("圣殊", "糖伴西红柿", "玄幻", ["天才", "修炼", "热血"], "圣殊之路", 8.2, 2400000),
            ("万相之王", "天蚕土豆", "玄幻", ["升级", "热血", "爽文"], "万相之王，一切皆为我所用", 8.5, 4200000),
            ("一剑独尊", "青鸾峰上", "仙侠", ["剑道", "独尊", "热血"], "一剑可斩天地", 9.0, 3800000),
            ("道诡异仙", "狐尾的笔", "仙侠", ["诡异", "修仙", "克苏鲁"], "一个疯狂的修仙世界", 9.3, 3500000),
            ("全球高武", "老鹰吃小鸡", "都市", ["武道", "升级", "全球"], "全球进入高武时代", 8.1, 5600000),
            ("深空彼岸", "辰东", "科幻", ["进化", "宇宙", "热血"], "深空尽头文明的火种", 8.8, 2800000),
            ("大奉打更人", "卖报小郎君", "仙侠", ["探案", "权谋", "幽默"], "我是大奉的守夜人", 9.1, 4800000),
            ("诡秘之主", "爱潜水的乌贼", "奇幻", ["蒸汽朋克", "序列", "克苏鲁"], "在诡秘的世界中攀登序列", 9.5, 3600000),
            ("宿命之环", "爱潜水的乌贼", "奇幻", ["诡秘", "命运", "环"], "命运的齿轮开始转动", 9.0, 2200000),
        ]
        items = []
        for idx, (title, author, cat, tags, desc, score, wc) in enumerate(demo_books[:20], 1):
            items.append(NovelItem(
                title=title, author=author, category=cat, tags=tags,
                description=desc, score=score, word_count=wc, rank_position=idx,
            ))
        return items
