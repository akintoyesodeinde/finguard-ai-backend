"""Central import registry ensuring all 48 SQLAlchemy models attach to Base.metadata."""

from app.infrastructure.messaging.models import OutboxEventModel, ProcessedEventModel
from app.modules.alerts.infrastructure.models import FraudAlertModel
from app.modules.audit.infrastructure.models import AuditLogModel
from app.modules.customers.infrastructure.models import (
    BeneficiaryModel,
    CustomerDeviceModel,
    CustomerModel,
    CustomerProfileModel,
)
from app.modules.fraud_rules.infrastructure.models import (
    FraudRuleModel,
    FraudRuleVersionModel,
    RuleEvaluationModel,
)
from app.modules.identity.infrastructure.models import (
    ApiClientModel,
    MembershipRoleModel,
    PermissionModel,
    RoleModel,
    RolePermissionModel,
    UserModel,
    UserSessionModel,
)
from app.modules.integrations.infrastructure.models import (
    OrganizationIntegrationModel,
    PaymentProviderModel,
    ProviderEventModel,
    WebhookDeliveryModel,
)
from app.modules.investigations.infrastructure.models import (
    CaseAlertModel,
    CaseCommentModel,
    CaseEvidenceModel,
    CaseStatusHistoryModel,
    FraudLabelModel,
    InvestigationCaseModel,
)
from app.modules.machine_learning.infrastructure.models import (
    MLDatasetModel,
    MLDriftReportModel,
    MLModelDeploymentModel,
    MLModelMetricModel,
    MLModelModel,
    MLModelVersionModel,
    MLPredictionModel,
    MLTrainingRunModel,
)
from app.modules.notifications.infrastructure.models import NotificationModel
from app.modules.organizations.infrastructure.models import (
    OrganizationMembershipModel,
    OrganizationModel,
)
from app.modules.reporting.infrastructure.models import ReportJobModel
from app.modules.risk_scoring.infrastructure.models import (
    ApprovalRequestModel,
    RiskAssessmentModel,
    RiskDecisionModel,
    RiskFactorModel,
    RiskPolicyModel,
    RiskPolicyVersionModel,
)
from app.modules.simulation.infrastructure.models import SimulationRunModel
from app.modules.transactions.infrastructure.models import (
    IdempotencyKeyModel,
    TransactionFeatureModel,
    TransactionMetadataModel,
    TransactionModel,
    TransactionStatusHistoryModel,
)

__all__ = [
    "ApiClientModel",
    "ApprovalRequestModel",
    "AuditLogModel",
    "BeneficiaryModel",
    "CaseAlertModel",
    "CaseCommentModel",
    "CaseEvidenceModel",
    "CaseStatusHistoryModel",
    "CustomerDeviceModel",
    "CustomerModel",
    "CustomerProfileModel",
    "FraudAlertModel",
    "FraudLabelModel",
    "FraudRuleModel",
    "FraudRuleVersionModel",
    "IdempotencyKeyModel",
    "InvestigationCaseModel",
    "MLDatasetModel",
    "MLDriftReportModel",
    "MLModelDeploymentModel",
    "MLModelMetricModel",
    "MLModelModel",
    "MLModelVersionModel",
    "MLPredictionModel",
    "MLTrainingRunModel",
    "MembershipRoleModel",
    "NotificationModel",
    "OrganizationIntegrationModel",
    "OrganizationMembershipModel",
    "OrganizationModel",
    "OutboxEventModel",
    "PaymentProviderModel",
    "PermissionModel",
    "ProcessedEventModel",
    "ProviderEventModel",
    "ReportJobModel",
    "RiskAssessmentModel",
    "RiskDecisionModel",
    "RiskFactorModel",
    "RiskPolicyModel",
    "RiskPolicyVersionModel",
    "RoleModel",
    "RolePermissionModel",
    "RuleEvaluationModel",
    "SimulationRunModel",
    "TransactionFeatureModel",
    "TransactionMetadataModel",
    "TransactionModel",
    "TransactionStatusHistoryModel",
    "UserModel",
    "UserSessionModel",
    "WebhookDeliveryModel",
]
