"""Import all models so SQLAlchemy metadata (and Alembic) sees every table."""

from app.models.department import Department
from app.models.user import Role, User
from app.models.ticket import (
    SolutionConfidence, Ticket, TicketAssignment, TicketCategory, TicketEscalation, TicketEvent,
    TicketFeedback, TicketMessage, TicketSolution, TicketStatus, TroubleshootingStep,
)
from app.models.agent import AgentAction, AgentRun, AuditLog, Incident, LLMUsageLog
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.models.conversation import Conversation
from app.models.attachment import Attachment
from app.models.auth import AuthSession, LoginThrottle
from app.models.catalog import (
    AllowedDomain, ChatPrompt, ClassificationIntent, ExternalOutageNews, ExternalService, MonitoredEndpoint,
)

__all__ = [
    "AllowedDomain", "Attachment", "AuthSession", "LoginThrottle",
    "ChatPrompt", "ClassificationIntent", "ExternalOutageNews", "ExternalService", "MonitoredEndpoint",
    "Department", "Role", "User", "SolutionConfidence", "Ticket", "TicketAssignment",
    "TicketCategory", "TicketEscalation", "TicketEvent", "TicketFeedback", "TicketMessage",
    "TicketSolution", "TicketStatus", "TroubleshootingStep", "AgentAction", "AgentRun",
    "AuditLog", "Incident", "LLMUsageLog", "KnowledgeChunk", "KnowledgeDocument", "Conversation",
]
