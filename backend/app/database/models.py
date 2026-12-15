from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, LargeBinary, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def new_id() -> str:
    return uuid4().hex


class Base(DeclarativeBase):
    def as_dict(self, *exclude: str) -> dict:
        out = {}
        for column in self.__table__.columns:
            if column.name in exclude:
                continue
            value = getattr(self, column.name)
            out[column.name] = value.isoformat() + "Z" if isinstance(value, datetime) else value
        return out


class Record(Base):
    __abstract__ = True
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class UserPreference(Base):
    __tablename__ = "user_preferences"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)


class Project(Record):
    __tablename__ = "projects"
    name: Mapped[str] = mapped_column(String(200))
    path: Mapped[str] = mapped_column(Text, unique=True)
    repo_url: Mapped[str | None] = mapped_column(Text)
    stack: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(30), default="active")
    notes: Mapped[str] = mapped_column(Text, default="")
    # When true, level-3 edits inside this folder run without a prompt.
    trusted: Mapped[bool] = mapped_column(default=False)


class ProjectTask(Record):
    __tablename__ = "project_tasks"
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="todo")
    due_at: Mapped[datetime | None]


class Conversation(Record):
    __tablename__ = "conversations"
    title: Mapped[str] = mapped_column(String(200), default="New conversation")
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"))
    summary: Mapped[str] = mapped_column(Text, default="")
    summarized_count: Mapped[int] = mapped_column(default=0)
    messages: Mapped[list["Message"]] = relationship(cascade="all, delete-orphan", order_by="Message.seq")


class Message(Record):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_conv_seq", "conversation_id", "seq", unique=True),)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    seq: Mapped[int]
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class Memory(Record):
    __tablename__ = "memories"
    category: Mapped[str] = mapped_column(String(30), index=True)
    content: Mapped[str] = mapped_column(Text)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(30), default="user")
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    expires_at: Mapped[datetime | None]


class AgentTask(Record):
    __tablename__ = "agent_tasks"
    agent: Mapped[str] = mapped_column(String(40))
    goal: Mapped[str] = mapped_column(Text)
    conversation_id: Mapped[str | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    result: Mapped[str] = mapped_column(Text, default="")
    origin: Mapped[str] = mapped_column(String(64), default="local")
    finished_at: Mapped[datetime | None]


class AgentExecution(Record):
    __tablename__ = "agent_executions"
    task_id: Mapped[str] = mapped_column(ForeignKey("agent_tasks.id", ondelete="CASCADE"), index=True)
    step: Mapped[int]
    model: Mapped[str] = mapped_column(String(120))
    output: Mapped[str] = mapped_column(Text, default="")


class AIProvider(Record):
    __tablename__ = "ai_providers"
    name: Mapped[str] = mapped_column(String(50), unique=True)
    kind: Mapped[str] = mapped_column(String(20))  # ollama | openai | anthropic
    base_url: Mapped[str] = mapped_column(Text)
    local: Mapped[bool] = mapped_column(default=False)
    enabled: Mapped[bool] = mapped_column(default=False)


class AIModel(Record):
    __tablename__ = "ai_models"
    __table_args__ = (Index("ix_models_provider_name", "provider_id", "name", unique=True),)
    provider_id: Mapped[str] = mapped_column(ForeignKey("ai_providers.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    capabilities: Mapped[list] = mapped_column(JSON, default=list)
    input_cost: Mapped[float | None] = mapped_column(Float)  # USD per million tokens
    output_cost: Mapped[float | None] = mapped_column(Float)


class VoiceProfile(Record):
    __tablename__ = "voice_profiles"
    name: Mapped[str] = mapped_column(String(80))
    engine: Mapped[str] = mapped_column(String(20))
    voice: Mapped[str] = mapped_column(String(120))
    language: Mapped[str] = mapped_column(String(10))
    rate: Mapped[int] = mapped_column(default=180)


class ToolExecution(Record):
    __tablename__ = "tool_executions"
    task_id: Mapped[str | None] = mapped_column(ForeignKey("agent_tasks.id", ondelete="SET NULL"), index=True)
    tool: Mapped[str] = mapped_column(String(60), index=True)
    args: Mapped[dict] = mapped_column(JSON)
    level: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))
    output: Mapped[str] = mapped_column(Text, default="")
    duration_ms: Mapped[int] = mapped_column(default=0)


class ApprovalRequest(Record):
    __tablename__ = "approval_requests"
    tool: Mapped[str] = mapped_column(String(60))
    digest: Mapped[str] = mapped_column(String(64))
    level: Mapped[int]
    action: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text, default="")
    target: Mapped[str] = mapped_column(Text, default="")
    files: Mapped[list] = mapped_column(JSON, default=list)
    commands: Mapped[list] = mapped_column(JSON, default=list)
    preview: Mapped[str] = mapped_column(Text, default="")
    expected: Mapped[str] = mapped_column(Text, default="")
    origin: Mapped[str] = mapped_column(String(64), default="local")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    decided_by: Mapped[str | None] = mapped_column(String(64))
    decided_at: Mapped[datetime | None]


class AuditLog(Base):
    __tablename__ = "audit_logs"
    seq: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    actor: Mapped[str] = mapped_column(String(64))
    event: Mapped[str] = mapped_column(String(60), index=True)
    detail: Mapped[dict] = mapped_column(JSON)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class RemoteDevice(Record):
    __tablename__ = "remote_devices"
    name: Mapped[str] = mapped_column(String(100))
    os: Mapped[str] = mapped_column(String(60), default="")
    secret_hash: Mapped[str] = mapped_column(String(64))
    max_level: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    last_seen_at: Mapped[datetime | None]


class RemoteSession(Record):
    __tablename__ = "remote_sessions"
    device_id: Mapped[str] = mapped_column(ForeignKey("remote_devices.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    revoked: Mapped[bool] = mapped_column(default=False)


class Notification(Record):
    __tablename__ = "notifications"
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    read: Mapped[bool] = mapped_column(default=False)


class ResearchDocument(Record):
    __tablename__ = "research_documents"
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    sources: Mapped[list] = mapped_column(JSON, default=list)


class SecurityFinding(Record):
    __tablename__ = "security_findings"
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    severity: Mapped[str] = mapped_column(String(12))
    rule: Mapped[str] = mapped_column(String(80))
    location: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")


class UsageRecord(Record):
    __tablename__ = "usage_records"
    provider: Mapped[str] = mapped_column(String(50), index=True)
    model: Mapped[str] = mapped_column(String(120))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    latency_ms: Mapped[int] = mapped_column(default=0)
