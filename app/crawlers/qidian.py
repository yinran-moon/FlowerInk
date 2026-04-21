"""起点中文网榜单爬取 - 使用 Playwright 无头浏览器绕过 JS 反爬"""

import asyncio
import httpx
from bs4 import BeautifulSoup
from app.crawlers.base import BaseCrawler, NovelItem, CrawlResult

_PLAYWRIGHT_AVAILABLE = False
try:
    from playwright.async_api import async_playwright
    _PLAYWRIGHT_AVAILABLE = True
except ImportError:
    pass


class QidianCrawler(BaseCrawler):
    source_name = "起点中文网"

    RANK_URLS = {
        "hot": "https://www.qidian.com/rank/hotsales/",
        "recommend": "https://www.qidian.com/rank/recom/",
        "collect": "https://www.qidian.com/rank/collect/",
        "finish": "https://www.qidian.com/rank/fin/",
        "update": "https://www.qidian.com/rank/update/",
    }

    def available_rank_types(self) -> list[dict]:
        return [
            {"key": "hot", "label": "畅销榜"},
            {"key": "recommend", "label": "推荐榜"},
            {"key": "collect", "label": "收藏榜"},
            {"key": "finish", "label": "完本榜"},
            {"key": "update", "label": "更新榜"},
        ]

    async def fetch_ranking(self, rank_type: str = "hot") -> CrawlResult:
        url = self.RANK_URLS.get(rank_type, self.RANK_URLS["hot"])

        if _PLAYWRIGHT_AVAILABLE:
            items = await self._fetch_with_playwright(url)
            if items:
                return CrawlResult(items=items)

        items = await self._fetch_with_httpx(url)
        if items:
            return CrawlResult(items=items)

        return CrawlResult(items=self._get_demo_data(rank_type), is_demo=True)

    async def _fetch_with_playwright(self, url: str) -> list[NovelItem]:
        """用 Playwright 渲染 JS 后提取真实数据"""
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
                )
                context = await browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/131.0.0.0 Safari/537.36"
                    ),
                    viewport={"width": 1920, "height": 1080},
                    locale="zh-CN",
                )
                page = await context.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=20000)
                await page.wait_for_timeout(3000)

                try:
                    await page.wait_for_selector(
                        "div.book-mid-info, li.book-img-text, div.rank-list",
                        timeout=8000,
                    )
                except Exception:
                    pass

                html = await page.content()
                await browser.close()

            return self._parse_html(html)
        except Exception:
            return []

    async def _fetch_with_httpx(self, url: str) -> list[NovelItem]:
        """httpx 简单请求 - 起点通常会返回 probe.js 导致失败"""
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/131.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
        }
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=15) as client:
                resp = await client.get(url, headers=headers)
                resp.raise_for_status()
                if "probe.js" in resp.text or len(resp.text) < 500:
                    return []
                return self._parse_html(resp.text)
        except Exception:
            return []

    def _parse_html(self, html: str) -> list[NovelItem]:
        soup = BeautifulSoup(html, "lxml")
        items: list[NovelItem] = []

        book_list = soup.select(
            "div.book-mid-info, li.book-img-text, "
            "div.rank-list table tr"
        )
        if not book_list:
            return []

        for idx, el in enumerate(book_list[:30], 1):
            title_el = el.select_one(
                "h2 a, h4 a, .book-name a, td.name a, .book-mid-info h2 a"
            )
            author_el = el.select_one(
                "a.name, .author a, td.author a, a.writer"
            )
            cat_el = el.select_one(
                "a.go-sub-type, .tag-small, td.cat a, a[href*='sitemap']"
            )
            intro_el = el.select_one("p.intro, .book-desc, .intro")
            tags = [t.get_text(strip=True) for t in el.select("span.tag, a.tag")]

            title = title_el.get_text(strip=True) if title_el else ""
            if not title:
                continue

            href = ""
            if title_el and title_el.get("href"):
                href = title_el["href"]
                if href and not href.startswith("http"):
                    href = "https:" + href if href.startswith("//") else \
                           "https://www.qidian.com" + href

            items.append(NovelItem(
                title=title,
                author=author_el.get_text(strip=True) if author_el else "",
                category=cat_el.get_text(strip=True) if cat_el else "",
                tags=tags,
                description=intro_el.get_text(strip=True) if intro_el else "",
                rank_position=idx,
                url=href,
            ))

        return items

    def _get_demo_data(self, rank_type: str) -> list[NovelItem]:
        """当爬取失败时返回演示数据"""
        demo_books = [
            ("道诡异仙", "狐尾的笔", "仙侠", ["诡异", "修仙", "克苏鲁"], "一个疯狂的修仙世界", 9.2, 3500000),
            ("深空彼岸", "辰东", "科幻", ["进化", "宇宙", "热血"], "在深空尽头，文明的火种永不熄灭", 8.8, 2800000),
            ("万相之王", "天蚕土豆", "玄幻", ["升级", "热血", "爽文"], "万相之王，一切皆为我所用", 8.5, 4200000),
            ("神印王座2", "唐家三少", "玄幻", ["骑士", "魔法", "续作"], "神印王座的全新篇章", 8.3, 1500000),
            ("宿命之环", "爱潜水的乌贼", "奇幻", ["诡秘", "命运", "环"], "命运的齿轮开始转动", 9.0, 2200000),
            ("帝霸", "厌笔萧生", "仙侠", ["无敌", "装逼", "打脸"], "万古一帝，谁与争锋", 7.8, 18000000),
            ("星门", "辰东", "科幻", ["星际", "进化", "末世"], "星门之后，是全新的纪元", 8.6, 3100000),
            ("全球高武", "老鹰吃小鸡", "都市", ["武道", "升级", "全球"], "全球进入高武时代", 8.1, 5600000),
            ("大奉打更人", "卖报小郎君", "仙侠", ["探案", "权谋", "幽默"], "我是大奉的守夜人", 9.1, 4800000),
            ("诡秘之主", "爱潜水的乌贼", "奇幻", ["蒸汽朋克", "序列", "克苏鲁"], "在诡秘的世界中攀登序列", 9.5, 3600000),
            ("斗破苍穹", "天蚕土豆", "玄幻", ["升级", "斗气", "经典"], "三十年河东三十年河西", 8.0, 5300000),
            ("完美世界", "辰东", "仙侠", ["荒古", "热血", "天才"], "一粒尘可湮灭一切", 8.9, 4100000),
            ("凡人修仙传", "忘语", "仙侠", ["凡人流", "修仙", "经典"], "凡人修仙，风雨兼程", 9.3, 7800000),
            ("遮天", "辰东", "仙侠", ["九天", "帝战", "热血"], "遮天之上，还有什么", 9.0, 5500000),
            ("我师兄实在太稳健了", "言归正传", "仙侠", ["稳健", "搞笑", "洪荒"], "苟到最后就是赢", 8.7, 3200000),
            ("夜的命名术", "会说话的肘子", "科幻", ["废土", "幽默", "冒险"], "在黑夜中寻找光明", 8.4, 2900000),
            ("修仙归来在都市", "无极", "都市", ["修仙", "都市", "回归"], "修仙大佬回归都市", 7.5, 2100000),
            ("全职法师", "乱", "奇幻", ["法师", "升级", "都市"], "魔法与现代的碰撞", 7.9, 6200000),
            ("牧龙师", "更俗", "玄幻", ["龙", "宠兽", "冒险"], "驯龙者的传奇", 8.2, 3800000),
            ("剑来", "烽火戏诸侯", "仙侠", ["剑道", "文青", "深度"], "持剑少年的远游", 9.4, 4500000),
        ]
        items = []
        for idx, (title, author, cat, tags, desc, score, wc) in enumerate(demo_books[:20], 1):
            items.append(NovelItem(
                title=title, author=author, category=cat, tags=tags,
                description=desc, score=score, word_count=wc, rank_position=idx,
            ))
        return items
