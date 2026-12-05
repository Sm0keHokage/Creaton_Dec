import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.schema import PromptCreate, PromptUpdate, PromptResponse
from app.db.database import get_db_write, get_db
from app.db.repositories import PromptRepository
from app.dependencies import verify_api_key

router = APIRouter(prefix="/prompts", tags=["Prompts"])


@router.post("", response_model=PromptResponse, status_code=201)
async def create_prompt(
    data: PromptCreate,
    api_key: str = Depends(verify_api_key),
    session: AsyncSession = Depends(get_db_write),
):
    return await PromptRepository.create(session, data)


@router.get("", response_model=List[PromptResponse])
async def list_prompts(
    source: Optional[str] = None,
    api_key: str = Depends(verify_api_key),
    session: AsyncSession = Depends(get_db),
):
    return await PromptRepository.get_all(session, source=source)


@router.get("/{prompt_id}", response_model=PromptResponse)
async def get_prompt(
    prompt_id: uuid.UUID,
    api_key: str = Depends(verify_api_key),
    session: AsyncSession = Depends(get_db),
):
    prompt = await PromptRepository.get_by_id(session, prompt_id)
    if not prompt:
        raise HTTPException(404, "Prompt not found")
    return prompt


@router.patch("/{prompt_id}", response_model=PromptResponse)
async def update_prompt(
    prompt_id: uuid.UUID,
    data: PromptUpdate,
    api_key: str = Depends(verify_api_key),
    session: AsyncSession = Depends(get_db_write),
):
    prompt = await PromptRepository.update(session, prompt_id, data)
    if not prompt:
        raise HTTPException(404, "Prompt not found")
    return prompt


@router.delete("/{prompt_id}", status_code=204)
async def delete_prompt(
    prompt_id: uuid.UUID,
    api_key: str = Depends(verify_api_key),
    session: AsyncSession = Depends(get_db_write),
):
    deleted = await PromptRepository.delete(session, prompt_id)
    if not deleted:
        raise HTTPException(404, "Prompt not found")