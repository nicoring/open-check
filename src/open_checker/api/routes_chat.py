"""Drill-down conversations with the agent."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from ..models import ChatMessage, Conversation, Flow, Project, Run, WikiProposal
from .schemas import ChatMessageOut, ConversationDetail, ConversationIn, ConversationOut, MessageIn
from .state import SessionDep, StateDep, get_or_404, proposal_out

router = APIRouter(prefix="/api")


@router.get("/projects/{project_id}/conversations", response_model=list[ConversationOut])
def list_conversations(
    project_id: int, s: SessionDep, run_id: int | None = None, insight_key: str | None = None
) -> list[Conversation]:
    get_or_404(s, Project, project_id)
    q = select(Conversation).where(Conversation.project_id == project_id)
    if run_id is not None:
        q = q.where(Conversation.run_id == run_id)
    if insight_key is not None:
        q = q.where(Conversation.insight_key == insight_key)
    return list(s.scalars(q.order_by(Conversation.created_at.desc()).limit(100)))


@router.post("/projects/{project_id}/conversations", response_model=ConversationDetail, status_code=201)
def create_conversation(project_id: int, body: ConversationIn, state: StateDep) -> ConversationDetail:
    with state.db.session() as s:
        get_or_404(s, Project, project_id)
        flow_id = body.flow_id
        if body.run_id is not None:
            run = get_or_404(s, Run, body.run_id)
            if run.project_id != project_id:
                raise HTTPException(422, "Run belongs to another project")
            flow_id = flow_id or run.flow_id
        if flow_id is not None:
            flow = get_or_404(s, Flow, flow_id)
            if flow.project_id != project_id:
                raise HTTPException(422, "Flow belongs to another project")
        title = body.title or (body.message[:80] if body.message else "New conversation")
        conv = Conversation(
            project_id=project_id,
            flow_id=flow_id,
            run_id=body.run_id,
            insight_key=body.insight_key,
            title=title,
        )
        s.add(conv)
        s.flush()
        conv_id = conv.id
    if body.message:
        state.runtime.send_message(conv_id, body.message)
    return get_conversation(conv_id, state)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: int, state: StateDep) -> ConversationDetail:
    with state.db.session() as s:
        conv = get_or_404(s, Conversation, conversation_id)
        msgs = s.scalars(
            select(ChatMessage).where(ChatMessage.conversation_id == conv.id).order_by(ChatMessage.id)
        )
        props = s.scalars(
            select(WikiProposal)
            .where(WikiProposal.source == "chat", WikiProposal.source_ref == str(conv.id))
            .order_by(WikiProposal.id)
        )
        return ConversationDetail(
            **ConversationOut.model_validate(conv).model_dump(),
            messages=[ChatMessageOut.model_validate(m) for m in msgs],
            proposals=[proposal_out(state, s, p) for p in props],
        )


@router.post("/conversations/{conversation_id}/messages", response_model=ConversationDetail, status_code=202)
def send_message(conversation_id: int, body: MessageIn, state: StateDep) -> ConversationDetail:
    try:
        state.runtime.send_message(conversation_id, body.content)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    return get_conversation(conversation_id, state)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, s: SessionDep) -> None:
    s.delete(get_or_404(s, Conversation, conversation_id))
