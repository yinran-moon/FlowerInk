"""FlowerInk 花墨 - Streamlit 公开版（v2 全功能对齐 FastAPI）
直接复用 services 层代码，无需经过 FastAPI 路由。
"""

import asyncio
import json
import re
import os
import time
from collections import Counter

import streamlit as st
import pandas as pd

# Streamlit Cloud 通过 secrets 注入环境变量
if hasattr(st, "secrets"):
    for key in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL"):
        if key in st.secrets:
            os.environ[key] = st.secrets[key]

from app.database import init_db
from app.crawlers.zongheng import ZonghengCrawler
from app.crawlers.jjwxc import JjwxcCrawler, SUBCATEGORY_TO_MAJOR
from app.services.trend_analyzer import analyze_trends, save_ranking_to_db, get_historical_trends
from app.services.recommender import (
    PRESET_TAGS, save_user_taste, get_user_taste, delete_user_taste,
    recommend_by_taste, extract_taste_from_book, analyze_external_book,
)
from app.services.writer import (
    WRITING_STYLES, GENRE_TEMPLATES,
    generate_chapter, save_writing_project, get_writing_projects, get_writing_project,
    append_writing_project, update_writing_project,
)
from app.services.idea_generator import generate_ideas, merge_cross_platform_analysis
from app.config import get_openai_api_key, get_openai_base_url, get_openai_model


def run_async(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


CRAWLERS = {
    "zongheng": ("纵横中文网", ZonghengCrawler()),
    "jjwxc": ("晋江文学城", JjwxcCrawler()),
}
PLATFORM_ICONS = {"zongheng": "🖌️", "jjwxc": "🌸"}


# ══════════════════════════════════════════════════════════
#  辅助函数
# ══════════════════════════════════════════════════════════

def _ensure_taste():
    if "taste" not in st.session_state:
        st.session_state.taste = {
            "genres": [], "tropes": [], "protagonists": [],
            "plots": [], "moods": [], "custom_keywords": [], "free_text": "",
        }
    return st.session_state.taste


def import_tag_to_recommendation(tag_name: str) -> bool:
    taste = _ensure_taste()
    field_map = {"genre": "genres", "trope": "tropes", "protagonist": "protagonists", "plot": "plots", "mood": "moods"}
    for dim_key, dim_info in PRESET_TAGS.items():
        if tag_name in dim_info["items"]:
            field = field_map.get(dim_key)
            if field and tag_name not in taste[field]:
                taste[field].append(tag_name)
            return True
    if tag_name not in taste["custom_keywords"]:
        taste["custom_keywords"].append(tag_name)
    return True


def import_category_to_recommendation(category: str) -> bool:
    taste = _ensure_taste()
    if category in PRESET_TAGS["genre"]["items"] and category not in taste["genres"]:
        taste["genres"].append(category)
        return True
    return False


def inspire_writing_from_book(book: dict) -> bool:
    tags_raw = book.get("tags", "[]")
    tag_list = json.loads(tags_raw) if isinstance(tags_raw, str) else (tags_raw or [])
    st.session_state.writing_inspiration = {
        "source_book": book.get("title", "未知书籍"),
        "source_author": book.get("author", ""),
        "genre": book.get("category", ""),
        "tags": tag_list[:10],
        "description": book.get("description", ""),
        "suggested_protagonist": f"参考《{book.get('title', '')}》主角设定，可以是...",
        "suggested_world": f"类似《{book.get('title', '')}》的世界观，背景设定为...",
        "suggested_plots": "、".join(tag_list[:5]) if tag_list else "待定",
    }
    return True


def apply_inspiration_to_writing() -> dict:
    ins = st.session_state.get("writing_inspiration", {})
    if not ins:
        return {}
    return {
        "title": f"受《{ins.get('source_book', '')}》启发",
        "genre": ins.get("genre", ""),
        "protagonist": ins.get("suggested_protagonist", ""),
        "world_setting": ins.get("suggested_world", ""),
        "key_plots": ins.get("suggested_plots", ""),
        "outline": f"基于《{ins.get('source_book', '')}》的启发，创作一个全新故事：\n\n"
                   f"【参考元素】\n- 类型：{ins.get('genre', '')}\n- 标签：{', '.join(ins.get('tags', [])[:5])}\n\n"
                   f"【创新点】\n（请在这里写下你与参考书不同的地方...）\n",
    }


def _parse_llm_json(raw: str, extract_array: bool = False):
    """清洗 LLM 输出并解析 JSON（兼容 thinking 标签、markdown 围栏等）"""
    j = raw.strip()
    j = re.sub(r"<think>[\s\S]*?(</think>|$)", "", j).strip()
    j = re.sub(r"^```(?:json)?\s*", "", j)
    j = re.sub(r"\s*```$", "", j)
    if extract_array:
        m = re.search(r"\[[\s\S]*\]", j)
    else:
        m = re.search(r"\{[\s\S]*\}", j)
    if m:
        j = m.group()
    return json.loads(j)


def _stream_llm(messages, temperature=0.8, max_tokens=1500):
    """流式调用 LLM 并在 Streamlit 中实时显示（兼容 thinking 模型）"""
    from openai import AsyncOpenAI

    placeholder = st.empty()
    full_text = []

    async def _run():
        client = AsyncOpenAI(api_key=get_openai_api_key(), base_url=get_openai_base_url())
        s = await client.chat.completions.create(
            model=get_openai_model(), messages=messages,
            stream=True, temperature=temperature, max_tokens=max_tokens,
        )
        async for chunk in s:
            if chunk.choices and chunk.choices[0].delta.content:
                full_text.append(chunk.choices[0].delta.content)
                placeholder.markdown("".join(full_text))

    with st.spinner("AI 分析中..."):
        run_async(_run())
    return "".join(full_text)


def _collect_llm_raw(messages, temperature=0.9, max_tokens=2000) -> str:
    """非流式收集 LLM 完整输出（用于需要 JSON 解析的场景）"""
    from openai import AsyncOpenAI

    async def _run():
        client = AsyncOpenAI(api_key=get_openai_api_key(), base_url=get_openai_base_url())
        resp = await client.chat.completions.create(
            model=get_openai_model(), messages=messages,
            temperature=temperature, max_tokens=max_tokens,
        )
        return resp.choices[0].message.content or ""

    return run_async(_run())


# ── 页面配置 ──────────────────────────────────────────────
st.set_page_config(page_title="FlowerInk 花墨", page_icon="🌸", layout="wide", initial_sidebar_state="expanded")

st.markdown("""
<style>
    .block-container { padding-top: 2rem; }
    h1 { font-family: serif; }
    .stTabs [data-baseweb="tab-list"] { gap: 8px; }
    .stTabs [data-baseweb="tab"] { padding: 8px 20px; font-weight: 600; }
    div[data-testid="stMetric"] { background: rgba(255,255,255,.7); padding: 12px 16px; border-radius: 12px; border: 1px solid rgba(221,211,197,.35); }
</style>
""", unsafe_allow_html=True)

if "db_inited" not in st.session_state:
    run_async(init_db())
    st.session_state.db_inited = True


# ── 侧边栏 ───────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 🌸 花墨 FlowerInk")
    st.caption("小说趋势洞察与智能创作")
    st.divider()

    api_key_input = st.text_input("OpenAI API Key（AI 功能需要）", value=os.environ.get("OPENAI_API_KEY", ""), type="password", help="支持 OpenAI 兼容 API（DeepSeek、通义千问等）")
    if api_key_input:
        os.environ["OPENAI_API_KEY"] = api_key_input

    api_base = st.text_input("API Base URL", value=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    if api_base:
        os.environ["OPENAI_BASE_URL"] = api_base

    api_model = st.text_input("模型名称", value=os.environ.get("OPENAI_MODEL", "gpt-4o"))
    if api_model:
        os.environ["OPENAI_MODEL"] = api_model

    st.divider()
    with st.expander("💡 功能联动指南"):
        st.markdown("""
**数据流转**：
1. **趋势 → 推荐**：点击热门标签自动导入偏好
2. **推荐 → 创作**：点击「启发创作」提取灵感
3. **趋势 → 创作**：AI 基于趋势生成创作方案
        """)
    st.caption("以花为墨，书写万千故事")


# ── 主标签页 ──────────────────────────────────────────────
tab_trend, tab_rec, tab_write = st.tabs(["📊 趋势洞察", "💜 兰蕙推荐", "✒️ 墨笔创作"])


# ══════════════════════════════════════════════════════════
#  趋势洞察
# ══════════════════════════════════════════════════════════
with tab_trend:
    col_src, col_rank, col_btn = st.columns([2, 2, 1])

    with col_src:
        source_key = st.selectbox("选择平台", options=list(CRAWLERS.keys()), format_func=lambda k: f"{PLATFORM_ICONS.get(k, '')} {CRAWLERS[k][0]}")
    with col_rank:
        crawler_name, crawler = CRAWLERS[source_key]
        rank_types = crawler.available_rank_types()
        rank_key = st.selectbox("选择榜单", options=[rt["key"] for rt in rank_types], format_func=lambda k: next((rt["label"] for rt in rank_types if rt["key"] == k), k))
    with col_btn:
        st.write("")
        fetch_btn = st.button("🔄 刷新分析", use_container_width=True)

    if fetch_btn:
        with st.spinner(f"正在获取 {crawler_name} 数据..."):
            result = run_async(crawler.fetch_ranking(rank_key))
            run_async(save_ranking_to_db(crawler_name, rank_key, result.items))
            analysis = run_async(analyze_trends(result.items))
            st.session_state.trend_items = result.items
            st.session_state.trend_analysis = analysis
            st.session_state.trend_is_demo = result.is_demo
            st.session_state.trend_source_key = source_key
            st.session_state.trend_source_name = crawler_name
    elif "trend_analysis" not in st.session_state:
        st.info("👋 **欢迎使用趋势洞察**\n\n点击上方「🔄 刷新分析」按钮获取最新榜单数据")

    analysis = st.session_state.get("trend_analysis")
    items = st.session_state.get("trend_items", [])
    is_demo = st.session_state.get("trend_is_demo", False)

    if is_demo:
        st.warning("⚠️ 当前为演示数据 — 实际爬取失败或网络不通")

    if analysis:
        # 概览指标（对齐 FastAPI：只显示上榜作品和涉及类型）
        m1, m2 = st.columns(2)
        m1.metric("上榜作品", analysis.get("total_books", 0))
        m2.metric("涉及类型", len(analysis.get("category_distribution", [])))

        # 洞察
        insights = analysis.get("insights", [])
        if insights:
            st.markdown("#### 💡 趋势洞察")
            for ins in insights:
                st.markdown(f"- {ins}")

        # AI 功能区
        if get_openai_api_key():
            ai_col1, ai_col2, ai_col3 = st.columns(3)
            with ai_col1:
                ai_insight_btn = st.button("🤖 AI 深度分析", key="ai_insight_btn", use_container_width=True)
            with ai_col2:
                ai_features_btn = st.button("🎯 AI 特征提取", key="ai_features_btn", use_container_width=True)
            with ai_col3:
                ai_idea_btn = st.button("💡 AI 灵感生成", key="ai_idea_btn", use_container_width=True)

            if ai_insight_btn:
                st.markdown("#### 🤖 AI 深度洞察")
                cats = [c["name"] for c in analysis.get("category_distribution", [])[:8]]
                tags = [t["name"] for t in analysis.get("hot_tags", [])[:10]]
                tropes = [t["name"] for t in analysis.get("hot_tropes", [])[:8]]
                protags = [p["name"] for p in analysis.get("hot_protagonists", [])[:8]]
                moods = [m_["name"] for m_ in analysis.get("hot_moods", [])[:6]]
                prompt = f"""你是一位资深网文市场分析师。根据以下 {crawler_name} 平台的榜单趋势数据，给出 6-8 条深度市场洞察。

数据摘要：
- 上榜作品数：{analysis.get('total_books', 0)}
- 热门类型分布：{cats}
- 流行标签：{tags}
- 热门套路/梗：{tropes}
- 热门人设：{protags}
- 氛围风格：{moods}

要求：不要简单复述数据，给出有深度的分析和判断。包含市场趋势预测、创作建议、蓝海机会等。每条 30-60 字，编号列表。"""
                _stream_llm([
                    {"role": "system", "content": "你是专业的网文市场分析师。直接输出分析，不加开场白。"},
                    {"role": "user", "content": prompt},
                ])

            if ai_features_btn:
                st.markdown("#### 🎯 AI 智能特征提取")
                with st.spinner("AI 正在分析榜单书籍..."):
                    books_text = "\n".join(
                        f"《{it.title}》 类型:{it.category} 标签:{','.join(it.tags) if it.tags else '无'} 简介:{it.description[:120] if it.description else '无'}"
                        for it in items[:40]
                    )
                    prompt = f"""你是一位资深网文市场分析师。以下是 {crawler_name} 平台榜单上的作品列表：

{books_text}

请分析并提取以下 5 个维度各 **恰好 10 个** 最具代表性的条目（按热度从高到低排列）。
严格按以下 JSON 格式返回，不要添加任何其他文字：
{{"hot_tags":[{{"name":"标签名","count":数量}},...], "hot_tropes":[{{"name":"套路名","count":数量}},...], "hot_protagonists":[{{"name":"人设名","count":数量}},...], "hot_plots":[{{"name":"剧情要素","count":数量}},...], "hot_moods":[{{"name":"氛围风格","count":数量}},...] }}"""
                    raw = _collect_llm_raw([
                        {"role": "system", "content": "只输出纯 JSON，不加任何额外文字。"},
                        {"role": "user", "content": prompt},
                    ], temperature=0.7)
                    try:
                        ai_data = _parse_llm_json(raw)
                        for dim_name, dim_label in [("hot_tags", "🏷️ 标签"), ("hot_tropes", "🎭 套路"), ("hot_protagonists", "👤 人设"), ("hot_plots", "📖 剧情"), ("hot_moods", "🌈 氛围")]:
                            dim_items = ai_data.get(dim_name, [])[:10]
                            if dim_items:
                                st.markdown(f"**{dim_label}**：" + "  ".join(f"`{it['name']}({it.get('count', 1)})`" for it in dim_items))
                    except Exception as e:
                        st.error(f"AI 返回格式异常，请重试：{e}")

            if ai_idea_btn:
                st.markdown("#### 💡 AI 创作灵感")
                with st.spinner("AI 正在生成创作灵感（约需 30-60 秒）..."):
                    collected = []

                    async def _gen_ideas():
                        async for chunk in generate_ideas(analysis, crawler_name):
                            if chunk:
                                collected.append(chunk)

                    run_async(_gen_ideas())
                    raw_text = "".join(collected)
                    try:
                        idea_list = _parse_llm_json(raw_text, extract_array=True)
                        for idx, idea in enumerate(idea_list):
                            with st.expander(f"💡 方案 {idx + 1}：{idea.get('title', '未命名')}", expanded=(idx == 0)):
                                st.markdown(f"**类型**：{idea.get('genre', '')}  **风格**：{idea.get('style', '')}")
                                st.markdown(f"**主角**：{idea.get('protagonist', '')}")
                                st.markdown(f"**世界观**：{idea.get('world_setting', '')}")
                                st.markdown(f"**核心梗**：{idea.get('key_plots', '')}")
                                st.markdown(f"**梗概**：{idea.get('outline', '')}")
                                if st.button(f"✨ 采用方案 {idx + 1}", key=f"adopt_idea_{idx}"):
                                    st.session_state.w_loaded_proj = {
                                        "title": idea.get("title", ""),
                                        "genre": idea.get("genre", ""),
                                        "protagonist": idea.get("protagonist", ""),
                                        "world_setting": idea.get("world_setting", ""),
                                        "key_plots": idea.get("key_plots", ""),
                                        "outline": idea.get("outline", ""),
                                    }
                                    st.success("✅ 已采用，切换到「墨笔创作」标签开始创作")
                    except Exception as e:
                        st.warning(f"灵感生成完毕但解析失败：{e}")
                        st.text(raw_text[:500])

        # 热门类型快速导入
        st.markdown("#### 🔥 热门类型（点击导入到推荐）")
        cat_data = analysis.get("category_distribution", [])[:5]
        if cat_data:
            cat_cols = st.columns(5)
            for idx, cat in enumerate(cat_data):
                with cat_cols[idx]:
                    if st.button(f"{cat['name']}\n({cat['count']})", key=f"import_cat_{idx}", use_container_width=True):
                        if import_category_to_recommendation(cat["name"]):
                            st.success(f"✅ 已导入「{cat['name']}」")

        # 图表
        chart_col1, chart_col2 = st.columns(2)
        with chart_col1:
            st.markdown("#### 类型分布")
            cat_data = analysis.get("category_distribution", [])
            if cat_data:
                st.bar_chart(pd.DataFrame(cat_data).set_index("name")["count"], color="#d4607a")
        with chart_col2:
            st.markdown("#### 热门标签 TOP10")
            tag_data = analysis.get("hot_tags", [])[:10]
            if tag_data:
                st.bar_chart(pd.DataFrame(tag_data).set_index("name")["count"], color="#8b6cad")

        # 热门标签快速导入
        st.markdown("#### 🏷️ 热门标签（点击导入到推荐）")
        hot_tags = analysis.get("hot_tags", [])[:12]
        if hot_tags:
            tag_cols = st.columns(6)
            for idx, tag in enumerate(hot_tags):
                with tag_cols[idx % 6]:
                    if st.button(f"#{tag['name']} ({tag['count']})", key=f"import_tag_{idx}", use_container_width=True):
                        import_tag_to_recommendation(tag["name"])
                        st.success(f"✅ 已导入「{tag['name']}」")

        # 人设/套路
        trope_data = analysis.get("hot_tropes", [])
        protag_data = analysis.get("hot_protagonists", [])
        if trope_data or protag_data:
            tc1, tc2 = st.columns(2)
            with tc1:
                if trope_data:
                    st.markdown("#### 流行套路/梗")
                    st.bar_chart(pd.DataFrame(trope_data).set_index("name")["count"], color="#725494")
            with tc2:
                if protag_data:
                    st.markdown("#### 热门人设")
                    st.bar_chart(pd.DataFrame(protag_data).set_index("name")["count"], color="#e74c3c")

        plot_data = analysis.get("hot_plots", [])
        mood_data = analysis.get("hot_moods", [])
        if plot_data or mood_data:
            pm1, pm2 = st.columns(2)
            with pm1:
                if plot_data:
                    st.markdown("#### 热门剧情要素")
                    st.markdown(" ".join(f"`{p['name']}({p['count']})`" for p in plot_data))
            with pm2:
                if mood_data:
                    st.markdown("#### 氛围风格")
                    st.markdown(" ".join(f"`{m_['name']}({m_['count']})`" for m_ in mood_data))

        # 榜单详情
        with st.expander(f"📋 榜单详情（共 {len(items)} 部）", expanded=False):
            if items:
                rows = [{
                    "排名": it.rank_position, "书名": it.title, "作者": it.author,
                    "类型": it.category, "标签": "、".join(it.tags[:3]),
                    "评分": it.score if it.score else "",
                } for it in items]
                st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

        # 历史趋势
        history = run_async(get_historical_trends(source=st.session_state.get("trend_source_name", ""), days=30))
        if history:
            st.markdown("#### 📈 历史趋势变化（近30天）")
            df_hist = pd.DataFrame(history)
            if not df_hist.empty and "date" in df_hist.columns:
                cat_totals = df_hist.groupby("category")["count"].sum().sort_values(ascending=False)
                top_cats = cat_totals.head(6).index.tolist()
                df_filtered = df_hist[df_hist["category"].isin(top_cats)]
                pivot = df_filtered.pivot_table(index="date", columns="category", values="count", fill_value=0)
                st.line_chart(pivot)

        # 跨平台对比
        st.markdown("---")
        if st.button("🔀 跨平台对比分析", use_container_width=True):
            with st.spinner("正在抓取各平台数据并对比..."):
                default_rank = {"zongheng": "month_ticket", "jjwxc": "all"}
                compare_results = {}
                for key, (name, crwl) in CRAWLERS.items():
                    rt = default_rank.get(key, crwl.available_rank_types()[0]["key"])
                    res = run_async(crwl.fetch_ranking(rt))
                    run_async(save_ranking_to_db(name, rt, res.items))
                    ana = run_async(analyze_trends(res.items))
                    compare_results[key] = {"name": name, "analysis": ana, "top5": res.items[:5]}

                cols = st.columns(len(compare_results))
                for idx, (key, data) in enumerate(compare_results.items()):
                    with cols[idx]:
                        ana = data["analysis"]
                        st.markdown(f"**{PLATFORM_ICONS.get(key, '')} {data['name']}**")
                        st.metric("上榜作品", ana.get("total_books", 0))
                        top_cats = [c["name"] for c in ana.get("category_distribution", [])[:3]]
                        st.markdown(f"热门类型：{'、'.join(top_cats)}")
                        top_tags = [t["name"] for t in ana.get("hot_tags", [])[:5]]
                        st.markdown(f"流行标签：{'、'.join(top_tags)}")
                        st.markdown("**TOP 5 作品**")
                        for book in data["top5"]:
                            st.markdown(f"- 《{book.title}》{book.author}")

        # 晋江深度分析
        if source_key == "jjwxc":
            st.markdown("---")
            if st.button("🌸 晋江深度分析（大类拆分）", use_container_width=True):
                with st.spinner("正在进行晋江深度分析..."):
                    jj_crawler = CRAWLERS["jjwxc"][1]
                    jj_result = run_async(jj_crawler.fetch_ranking(rank_key))
                    all_items = jj_result.items
                    run_async(save_ranking_to_db(jj_crawler.source_name, rank_key, all_items))

                    major_groups = {}
                    for it in all_items:
                        major = SUBCATEGORY_TO_MAJOR.get(it.category, it.category) or "其他"
                        major_groups.setdefault(major, []).append(it)

                    st.markdown(f"#### 🌸 晋江深度分析（共 {len(all_items)} 部）")
                    for major, mitems in sorted(major_groups.items(), key=lambda x: -len(x[1])):
                        sub_counter = Counter(it.category for it in mitems if it.category)
                        m_analysis = run_async(analyze_trends(mitems))
                        with st.expander(f"**{major}**（{len(mitems)} 部）", expanded=False):
                            sub_str = "、".join(f"{k}({v})" for k, v in sub_counter.most_common(5))
                            st.markdown(f"小类分布：{sub_str}")
                            m_tags = [t["name"] for t in m_analysis.get("hot_tags", [])[:8]]
                            st.markdown(f"热门标签：{'、'.join(m_tags)}")
                            m_tropes = [t["name"] for t in m_analysis.get("hot_tropes", [])[:5]]
                            if m_tropes:
                                st.markdown(f"流行套路：{'、'.join(m_tropes)}")

                    if get_openai_api_key():
                        if st.button("🤖 AI 分析晋江趋势", key="jj_ai_trend"):
                            overall_analysis = run_async(analyze_trends(all_items))
                            overall_tags = [t["name"] for t in overall_analysis.get("hot_tags", [])[:10]]
                            overall_tropes = [t["name"] for t in overall_analysis.get("hot_tropes", [])[:8]]
                            overall_protags = [p["name"] for p in overall_analysis.get("hot_protagonists", [])[:8]]
                            overall_moods = [m_["name"] for m_ in overall_analysis.get("hot_moods", [])[:6]]

                            major_lines = []
                            for major, mitems in sorted(major_groups.items(), key=lambda x: -len(x[1])):
                                m_ana = run_async(analyze_trends(mitems))
                                m_tags = [t["name"] for t in m_ana.get("hot_tags", [])[:5]]
                                m_tropes = [t["name"] for t in m_ana.get("hot_tropes", [])[:3]]
                                m_subs = [it.category for it in mitems if it.category][:5]
                                major_lines.append(f"- {major}（{len(mitems)}部）：小类={m_subs}，标签={m_tags}，套路={m_tropes}")

                            prompt = f"""你是一位资深晋江文学城市场分析师。以下是当前晋江金榜的数据摘要：

全站热门标签：{overall_tags}
全站热门套路/梗：{overall_tropes}
全站热门人设：{overall_protags}
全站氛围风格：{overall_moods}

各大类详情：
{chr(10).join(major_lines)}

请分析当前晋江文学城的市场趋势和现象变化。给出 4-6 条深度洞察，最后 1-2 条创作者建议。编号列表格式。"""
                            _stream_llm([
                                {"role": "system", "content": "你是晋江文学城资深市场分析师。直接输出分析。"},
                                {"role": "user", "content": prompt},
                            ], max_tokens=2000)


# ══════════════════════════════════════════════════════════
#  兰蕙推荐
# ══════════════════════════════════════════════════════════
with tab_rec:
    st.markdown("### 兰蕙知己 · 个性推荐")
    st.caption("选择你的口味偏好，精准匹配想看的书")

    if "taste" not in st.session_state:
        saved = run_async(get_user_taste())
        st.session_state.taste = saved or {
            "genres": [], "tropes": [], "protagonists": [],
            "plots": [], "moods": [], "custom_keywords": [], "free_text": "",
        }

    taste = st.session_state.taste

    # 书名导入
    st.markdown("#### 📖 按书名导入口味")
    import_col1, import_col2 = st.columns([3, 1])
    with import_col1:
        book_title_input = st.text_input("输入书名", placeholder="例如：诡秘之主、天官赐福...", key="import_book_title")
    with import_col2:
        st.write("")
        import_book_btn = st.button("📖 导入", use_container_width=True)

    if import_book_btn and book_title_input.strip():
        with st.spinner(f"正在分析《{book_title_input}》..."):
            result = run_async(extract_taste_from_book(book_title_input.strip()))
            if result:
                st.success(f"✅ 已从本地数据库提取《{book_title_input}》的口味标签")
                if "imported_tags" in result:
                    st.markdown("导入的标签：" + " ".join(f"`{t}`" for t in result.get("imported_tags", {}).get("genres", []) + result.get("imported_tags", {}).get("tropes", [])))
                saved_taste = run_async(get_user_taste())
                if saved_taste:
                    st.session_state.taste = saved_taste
                    st.rerun()
            else:
                if get_openai_api_key():
                    try:
                        ai_result = run_async(analyze_external_book(book_title_input.strip()))
                        st.success(f"✅ AI 已分析《{book_title_input}》并提取口味标签")
                        saved_taste = run_async(get_user_taste())
                        if saved_taste:
                            st.session_state.taste = saved_taste
                            st.rerun()
                    except Exception as e:
                        st.error(f"分析失败：{e}")
                else:
                    st.warning(f"本地未找到《{book_title_input}》，配置 API Key 后可使用 AI 分析")

    st.markdown("---")

    # 偏好选择
    field_map = {"genre": "genres", "trope": "tropes", "protagonist": "protagonists", "plot": "plots", "mood": "moods"}
    for dim_key, dim_info in PRESET_TAGS.items():
        taste_field = field_map.get(dim_key, dim_key)
        current = taste.get(taste_field, [])
        selected = st.multiselect(dim_info["label"], options=dim_info["items"], default=[x for x in current if x in dim_info["items"]], key=f"taste_{dim_key}")
        taste[taste_field] = selected

    custom_kw = st.text_input("自定义关键词（逗号分隔）", value="、".join(taste.get("custom_keywords", [])))
    taste["custom_keywords"] = [w.strip() for w in custom_kw.replace(",", "、").split("、") if w.strip()]
    taste["free_text"] = st.text_area("自由描述你想看的内容", value=taste.get("free_text", ""), height=80)

    # 口味画像
    all_tags = []
    for f in ("genres", "tropes", "protagonists", "plots", "moods", "custom_keywords"):
        all_tags.extend(taste.get(f, []))
    if all_tags:
        st.markdown("**你的口味画像：** " + " ".join(f"`{t}`" for t in all_tags))

    # 按钮行
    btn_col1, btn_col2 = st.columns([3, 1])
    with btn_col1:
        save_rec_btn = st.button("💜 保存偏好并推荐", use_container_width=True)
    with btn_col2:
        clear_taste_btn = st.button("🗑️ 清除画像", use_container_width=True)

    if clear_taste_btn:
        run_async(delete_user_taste())
        st.session_state.taste = {"genres": [], "tropes": [], "protagonists": [], "plots": [], "moods": [], "custom_keywords": [], "free_text": ""}
        st.session_state.pop("recommendations", None)
        st.success("✅ 口味画像已清除")
        st.rerun()

    if save_rec_btn:
        with st.spinner("匹配中..."):
            run_async(save_user_taste(
                user_id="default", genres=taste.get("genres", []), tropes=taste.get("tropes", []),
                protagonists=taste.get("protagonists", []), plots=taste.get("plots", []),
                moods=taste.get("moods", []), custom_keywords=taste.get("custom_keywords", []),
                free_text=taste.get("free_text", ""),
            ))
            recs = run_async(recommend_by_taste(limit=12))
            st.session_state.recommendations = recs
            if recs:
                st.success(f"✅ 为你推荐了 {len(recs)} 本书籍")

    recs = st.session_state.get("recommendations", [])

    if not recs and "first_load_rec" not in st.session_state:
        st.session_state.first_load_rec = True
        if any(taste.get(f) for f in ["genres", "tropes", "moods", "custom_keywords"]):
            with st.spinner("为你推荐书籍..."):
                recs = run_async(recommend_by_taste(limit=12))
                st.session_state.recommendations = recs

    if recs:
        st.markdown(f"### 为你推荐 {len(recs)} 本")
        for i in range(0, len(recs), 2):
            cols = st.columns(2)
            for j, col in enumerate(cols):
                idx = i + j
                if idx >= len(recs):
                    break
                rec = recs[idx]
                with col:
                    tags_raw = rec.get("tags", "[]")
                    try:
                        tag_list = json.loads(tags_raw) if isinstance(tags_raw, str) else (tags_raw or [])
                    except (json.JSONDecodeError, TypeError):
                        tag_list = []

                    st.markdown(f"""
<div style="background:rgba(255,255,255,.8);border:1px solid rgba(221,211,197,.4);border-radius:12px;padding:16px;margin-bottom:12px;">
<div style="display:flex;justify-content:space-between;align-items:start;">
<div><strong>{rec['title']}</strong> <small style="color:#8b6cad;">{rec.get('category','')}</small><br/>
<small style="color:#8a7560;">{rec.get('author','')} · {rec.get('source','')}</small></div>
<div style="text-align:right;color:#8b6cad;font-size:1.4em;font-weight:bold;">{rec.get('match_score','')}</div></div>
<p style="color:#6e5c4a;font-size:.9em;margin:8px 0;">{rec.get('description','')[:80]}</p>
<div style="font-size:.8em;">{'  '.join(f'`{t}`' for t in tag_list[:5])}</div>
<div style="font-size:.8em;color:#3f7d52;margin-top:4px;">{'  '.join('✓ ' + r for r in rec.get('match_reasons', []))}</div>
</div>
""", unsafe_allow_html=True)

                    if st.button("💡 启发创作", key=f"inspire_{idx}", use_container_width=True):
                        if inspire_writing_from_book(rec):
                            st.success(f"✅ 已提取《{rec['title']}》的创作灵感")
                            st.info("💡 切换到「墨笔创作」标签开始创作")
    else:
        st.info("📚 **还没有推荐结果**\n\n请先选择阅读偏好或通过书名导入口味，然后点击「保存偏好并推荐」")


# ══════════════════════════════════════════════════════════
#  墨笔创作
# ══════════════════════════════════════════════════════════
with tab_write:
    st.markdown("### 墨笔生花 · 智能创作")
    st.caption("输入创意素材，选择文笔风格，AI 为你挥毫泼墨")

    if not get_openai_api_key():
        st.warning("请在左侧边栏配置 API Key 后使用写作功能")

    w_col1, w_col2 = st.columns([2, 3])

    with w_col1:
        st.markdown("#### ⚙️ 写作设置")
        w_title = st.text_input("作品标题", value="", key="w_title")
        w_genre = st.selectbox("作品类型", options=[""] + list(GENRE_TEMPLATES.keys()), format_func=lambda x: x if x else "不限类型")
        w_style = st.selectbox("文笔风格", options=list(WRITING_STYLES.keys()), format_func=lambda k: f"{WRITING_STYLES[k]['label']} — {WRITING_STYLES[k]['description']}")

        st.markdown("#### 🎛️ 生成参数")
        w_temp = st.slider("创意度", min_value=0.1, max_value=1.5, value=0.85, step=0.05)
        temp_label = "保守稳重" if w_temp <= 0.3 else "均衡平稳" if w_temp <= 0.7 else "灵感涌动" if w_temp <= 1.0 else "天马行空"
        st.caption(f"当前：{temp_label}")

        w_max_tokens = st.slider("生成长度", min_value=512, max_value=8192, value=4096, step=256)

        projects = run_async(get_writing_projects())
        if projects:
            st.markdown("#### 📚 历史作品")
            proj_options = {p["id"]: f"{p['title']} ({p.get('style', '')}, {p.get('created_at', '')})" for p in projects}
            selected_proj_id = st.selectbox("加载历史项目", options=[""] + list(proj_options.keys()), format_func=lambda x: proj_options.get(x, "选择项目..."), key="load_proj")
            if selected_proj_id and st.button("📂 加载此项目"):
                proj = run_async(get_writing_project(selected_proj_id))
                if proj:
                    st.session_state.w_loaded_proj = proj
                    st.rerun()

    with w_col2:
        st.markdown("#### 📝 创作素材")

        inspiration = st.session_state.get("writing_inspiration")
        if inspiration:
            st.info(f"💡 **灵感来源**：《{inspiration.get('source_book', '')}》\n\n📚 类型：{inspiration.get('genre', '')}  🏷️ 标签：{', '.join(inspiration.get('tags', [])[:5])}")
            col_apply, col_clear = st.columns([3, 1])
            with col_apply:
                if st.button("✨ 应用灵感", use_container_width=True, type="primary"):
                    st.session_state.w_loaded_proj = apply_inspiration_to_writing()
                    st.session_state.pop("writing_inspiration", None)
                    st.rerun()
            with col_clear:
                if st.button("🗑️ 清除", use_container_width=True, key="clear_insp"):
                    st.session_state.pop("writing_inspiration", None)
                    st.rerun()

        # AI 趋势建议（LLM 版本，对齐 FastAPI 的 trend-suggestion）
        trend_sug_col1, trend_sug_col2 = st.columns(2)
        with trend_sug_col1:
            trend_sug_btn = st.button("📊 AI 趋势创作建议", use_container_width=True, disabled=not get_openai_api_key())
        with trend_sug_col2:
            trend_sug_simple_btn = st.button("📊 快速趋势建议（无需AI）", use_container_width=True)

        if trend_sug_simple_btn:
            a = st.session_state.get("trend_analysis", {})
            if a:
                hot_genres = [c["name"] for c in a.get("category_distribution", [])[:3]]
                hot_tags = [t["name"] for t in a.get("hot_tags", [])[:8]]
                hot_tropes = [t["name"] for t in a.get("hot_tropes", [])[:5]]
                st.session_state.w_loaded_proj = {
                    "title": f"{hot_genres[0] if hot_genres else ''}题材新作",
                    "genre": hot_genres[0] if hot_genres else "",
                    "protagonist": f"具有「{hot_tropes[0] if hot_tropes else ''}」特质的主角",
                    "world_setting": f"设定在一个{hot_genres[0] if hot_genres else ''}世界",
                    "key_plots": "、".join(hot_tropes[:3]) if hot_tropes else "",
                    "outline": f"融合当前热门元素：{', '.join(hot_tags[:5])}",
                }
                st.success("✅ 已根据趋势填充")
                st.rerun()
            else:
                st.warning("请先在「趋势洞察」页面获取数据")

        if trend_sug_btn:
            with st.spinner("AI 正在基于趋势数据生成创作方案（约需 30-60 秒）..."):
                category_counter = Counter()
                tag_counter = Counter()
                trope_names, protag_names, mood_names, platform_names = [], [], [], []

                for key, (name, crwl) in CRAWLERS.items():
                    platform_names.append(name)
                    res = run_async(crwl.fetch_ranking(crwl.available_rank_types()[0]["key"]))
                    run_async(save_ranking_to_db(name, "hot", res.items))
                    ana = run_async(analyze_trends(res.items))
                    for cat in ana.get("category_distribution", []):
                        category_counter[cat["name"]] += cat["count"]
                    for tag in ana.get("hot_tags", []):
                        tag_counter[tag["name"]] += tag["count"]
                    for t in ana.get("hot_tropes", []):
                        if t["name"] not in trope_names:
                            trope_names.append(t["name"])
                    for p in ana.get("hot_protagonists", []):
                        if p["name"] not in protag_names:
                            protag_names.append(p["name"])
                    for m_ in ana.get("hot_moods", []):
                        if m_["name"] not in mood_names:
                            mood_names.append(m_["name"])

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
{{"title": "建议的书名", "genre": "推荐类型", "protagonist": "主角人设描述（80字内）", "world_setting": "世界观设定（80字内）", "key_plots": "核心卖点（80字内）", "outline": "150字以内的故事梗概", "style": "推荐文笔风格（8种之一）"}}"""

                raw = _collect_llm_raw([
                    {"role": "system", "content": "你是专业的网文策划编辑。只输出 JSON，不加任何额外文字。"},
                    {"role": "user", "content": prompt},
                ])
                try:
                    suggestion = _parse_llm_json(raw)
                    st.session_state.w_loaded_proj = {
                        "title": suggestion.get("title", ""),
                        "genre": suggestion.get("genre", ""),
                        "protagonist": suggestion.get("protagonist", ""),
                        "world_setting": suggestion.get("world_setting", ""),
                        "key_plots": suggestion.get("key_plots", ""),
                        "outline": suggestion.get("outline", ""),
                    }
                    st.success(f"✅ AI 建议已填入：《{suggestion.get('title', '')}》")
                    st.rerun()
                except Exception as e:
                    st.error(f"AI 建议解析失败：{e}")
                    st.text(raw[:500])

        st.caption("以下字段均为可选，至少填写一项即可。")

        loaded = st.session_state.get("w_loaded_proj", {})
        w_protagonist = st.text_area("主角人设", value=loaded.get("protagonist", ""), height=60, placeholder="例如：张三，22岁，性格毒舌但内心温暖...")
        w_world = st.text_area("世界观 / 背景", value=loaded.get("world_setting", ""), height=60, placeholder="例如：末世三年后，丧尸进化出智慧...")
        w_plots = st.text_area("关键梗 / 剧情点", value=loaded.get("key_plots", ""), height=60, placeholder="例如：扮猪吃虎打脸、退婚后逆袭...")
        w_outline = st.text_area("故事大纲", value=loaded.get("outline", ""), height=100, placeholder="例如：\n第一章：主角在废墟中醒来...")

        has_input = any(x.strip() for x in [w_protagonist, w_world, w_plots, w_outline])

        if st.button("✒️ 开始创作", disabled=not has_input or not get_openai_api_key(), use_container_width=True):
            title = w_title or "未命名作品"
            proj_id = run_async(save_writing_project(title=title, outline=w_outline, style=w_style, genre=w_genre, protagonist=w_protagonist, world_setting=w_world, key_plots=w_plots))
            st.session_state.current_project_id = proj_id

            st.markdown("---")
            st.markdown(f"#### 📖 {title}")
            content_area = st.empty()
            collected = []

            async def _run_gen():
                async for chunk in generate_chapter(outline=w_outline, style=w_style, genre=w_genre, protagonist=w_protagonist, world_setting=w_world, key_plots=w_plots, temperature=w_temp, max_tokens=w_max_tokens):
                    collected.append(chunk)
                    content_area.markdown("".join(collected))

            run_async(_run_gen())
            full_content = "".join(collected)
            run_async(update_writing_project(proj_id, full_content))
            st.session_state.generated_content = full_content
            st.caption(f"字数：{len(full_content)} · 风格：{w_style} · 创意度：{w_temp}")
            st.success("创作完成！")

        if st.session_state.get("generated_content"):
            content = st.session_state.generated_content
            proj_id = st.session_state.get("current_project_id")
            st.download_button("📥 下载全文", data=content, file_name="novel.txt", mime="text/plain")

            if proj_id:
                st.markdown("---")
                st.markdown("#### 📖 续写下一章")
                cont_info = st.text_area("描述下一章内容要求", placeholder="例如：本章主角终于找到失散的师父...", height=60, key="cont_info")
                if st.button("📝 续写", disabled=not get_openai_api_key()):
                    proj = run_async(get_writing_project(proj_id))
                    if proj:
                        cont_area = st.empty()
                        cont_parts = []

                        async def _run_cont():
                            async for chunk in generate_chapter(outline=proj.get("outline", ""), style=proj.get("style", "通俗流畅"), genre=proj.get("genre", ""), chapter_info=cont_info, previous_context=proj.get("generated_content", ""), protagonist=proj.get("protagonist", ""), world_setting=proj.get("world_setting", ""), key_plots=proj.get("key_plots", ""), temperature=w_temp, max_tokens=w_max_tokens):
                                cont_parts.append(chunk)
                                cont_area.markdown("".join(cont_parts))

                        run_async(_run_cont())
                        new_text = "\n\n" + "".join(cont_parts)
                        run_async(append_writing_project(proj_id, new_text))
                        st.session_state.generated_content += new_text
                        st.success("续写完成！")
