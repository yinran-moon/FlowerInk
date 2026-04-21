"""个性化推荐 API"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.services.recommender import (
    get_preset_tags, save_user_taste, get_user_taste, delete_user_taste,
    recommend_by_taste, extract_taste_from_book, analyze_external_book,
)

router = APIRouter(prefix="/api/recommend", tags=["recommend"])


class TasteInput(BaseModel):
    genres: list[str] = []
    tropes: list[str] = []
    protagonists: list[str] = []
    plots: list[str] = []
    moods: list[str] = []
    custom_keywords: list[str] = []
    free_text: str = ""


@router.get("/preset-tags")
async def preset_tags():
    return get_preset_tags()


@router.post("/taste")
async def save_taste(data: TasteInput):
    taste_id = await save_user_taste(
        user_id="default",
        genres=data.genres,
        tropes=data.tropes,
        protagonists=data.protagonists,
        plots=data.plots,
        moods=data.moods,
        custom_keywords=data.custom_keywords,
        free_text=data.free_text,
    )
    return {"id": taste_id, "message": "偏好已保存"}


@router.get("/taste")
async def load_taste():
    taste = await get_user_taste()
    return taste or {}


@router.delete("/taste")
async def clear_taste():
    """清除用户的偏好画像"""
    deleted = await delete_user_taste()
    return {"message": "偏好已清除" if deleted else "暂无偏好数据", "deleted": deleted}


@router.get("/import-book")
async def import_book(title: str = "", author: str = ""):
    """根据书名搜索数据库，提取类型和标签作为偏好建议。
    本地未找到时自动调用 AI 分析。
    """
    if not title.strip():
        raise HTTPException(status_code=400, detail="请输入书名")
    result = await extract_taste_from_book(title.strip())
    if result:
        return result
    try:
        ai_result = await analyze_external_book(title.strip(), author.strip())
        return ai_result
    except ValueError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception:
        raise HTTPException(
            status_code=404,
            detail=f"未找到「{title}」的本地数据，AI 分析也暂时不可用，请稍后重试",
        )


@router.get("/suggestions")
async def get_suggestions(limit: int = 12, exclude: str = ""):
    """获取推荐列表。exclude 为逗号分隔的书名，用于排除已读/导入的书。"""
    exclude_titles = [t.strip() for t in exclude.split(",") if t.strip()] if exclude else []
    return await recommend_by_taste(limit=limit, exclude_titles=exclude_titles)
