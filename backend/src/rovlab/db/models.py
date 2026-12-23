"""Modelo de datos persistente (SQLAlchemy 2). Todo en unidades SI.

Los resultados no se guardan: se recalculan al momento desde estas tablas.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, ClassVar

from sqlalchemy import JSON, DateTime, Dialect, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


def utcnow() -> datetime:
    return datetime.now(UTC)


class UtcDateTime(TypeDecorator[datetime]):
    """Fecha y hora en UTC. SQLite no guarda la zona horaria: se guarda en UTC sin zona y
    se devuelve con `tzinfo=UTC`, para que la API la emita con «+00:00» y el navegador la
    muestre en la hora local correcta."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return None if value is None else value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        dict[str, Any]: JSON,
        datetime: UtcDateTime,
    }


class ConfigurationStatus(StrEnum):
    DRAFT = "draft"
    FROZEN = "frozen"


class Rov(Base):
    __tablename__ = "rov"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    rov_type: Mapped[str] = mapped_column(String(100), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    frame_origin_description: Mapped[str] = mapped_column(Text, default="")
    working_depth_m: Mapped[float | None] = mapped_column(default=None)
    """Profundidad de trabajo (m): la que se propone al calcular a profundidad."""
    solver_settings: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    """Puntos de montaje, componentes movibles y objetivo del solver (son del bastidor,
    comunes a todas sus configuraciones). Formato: `api.scenarios.SolverSettings`."""
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)

    configurations: Mapped[list[Configuration]] = relationship(
        back_populates="rov", cascade="all, delete-orphan", order_by="Configuration.id"
    )


class Configuration(Base):
    __tablename__ = "configuration"
    __table_args__ = (UniqueConstraint("rov_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    rov_id: Mapped[int] = mapped_column(ForeignKey("rov.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("configuration.id", ondelete="SET NULL")
    )
    status: Mapped[ConfigurationStatus] = mapped_column(
        String(16), default=ConfigurationStatus.DRAFT
    )
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    frozen_at: Mapped[datetime | None] = mapped_column(default=None)

    rov: Mapped[Rov] = relationship(back_populates="configurations")
    components: Mapped[list[ComponentRow]] = relationship(
        back_populates="configuration",
        cascade="all, delete-orphan",
        order_by="(ComponentRow.sort_order, ComponentRow.id)",
    )
    external_loads: Mapped[list[ExternalLoadRow]] = relationship(
        back_populates="configuration",
        cascade="all, delete-orphan",
        order_by="(ExternalLoadRow.sort_order, ExternalLoadRow.id)",
    )


class ComponentRow(Base):
    __tablename__ = "component"

    id: Mapped[int] = mapped_column(primary_key=True)
    configuration_id: Mapped[int] = mapped_column(
        ForeignKey("configuration.id", ondelete="CASCADE"), index=True
    )
    sort_order: Mapped[int] = mapped_column(default=0)

    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(50), default="")
    group: Mapped[str] = mapped_column("group_name", String(100), default="")
    installed: Mapped[bool] = mapped_column(default=True)
    quantity: Mapped[int] = mapped_column(default=1)

    mass_kg: Mapped[float]
    mass_source: Mapped[str] = mapped_column(String(20))
    mass_sigma_kg: Mapped[float | None] = mapped_column(default=None)

    displacement_type: Mapped[str] = mapped_column(String(20))
    volume_m3: Mapped[float]
    volume_source: Mapped[str] = mapped_column(String(20))
    volume_sigma_m3: Mapped[float | None] = mapped_column(default=None)

    cg_x_m: Mapped[float]
    cg_y_m: Mapped[float]
    cg_z_m: Mapped[float]
    cb_x_m: Mapped[float | None] = mapped_column(default=None)
    cb_y_m: Mapped[float | None] = mapped_column(default=None)
    cb_z_m: Mapped[float | None] = mapped_column(default=None)
    position_source: Mapped[str | None] = mapped_column(String(20), default=None)
    position_sigma_m: Mapped[float | None] = mapped_column(default=None)

    notes: Mapped[str] = mapped_column(Text, default="")
    # Forma para la flotación en superficie: fichero por contenido en DATOS/attachments.
    shape_sha256: Mapped[str | None] = mapped_column(String(64), default=None)
    # Malla del CAD para el visor 3D (incremento 9), también por contenido en attachments.
    mesh_sha256: Mapped[str | None] = mapped_column(String(64), default=None)
    # Curva de compresión [[profundidad m, fracción de volumen], ...] (incremento 6).
    compression: Mapped[list[list[float]] | None] = mapped_column(JSON, default=None)

    configuration: Mapped[Configuration] = relationship(back_populates="components")


class ExternalLoadRow(Base):
    __tablename__ = "external_load"

    id: Mapped[int] = mapped_column(primary_key=True)
    configuration_id: Mapped[int] = mapped_column(
        ForeignKey("configuration.id", ondelete="CASCADE"), index=True
    )
    sort_order: Mapped[int] = mapped_column(default=0)
    name: Mapped[str] = mapped_column(String(200))
    force_z_n: Mapped[float]
    x_m: Mapped[float]
    y_m: Mapped[float]
    z_m: Mapped[float]
    source: Mapped[str | None] = mapped_column(String(20), default=None)
    notes: Mapped[str] = mapped_column(Text, default="")

    configuration: Mapped[Configuration] = relationship(back_populates="external_loads")


class CatalogItem(Base):
    """Componente reutilizable entre ROV (incremento 6). La posición la pone cada ROV: aquí
    solo va el desplazamiento del CB respecto al CG."""

    __tablename__ = "catalog_item"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    category: Mapped[str] = mapped_column(String(50), default="")
    group: Mapped[str] = mapped_column("group_name", String(100), default="")
    displacement_type: Mapped[str] = mapped_column(String(20))
    mass_kg: Mapped[float]
    mass_source: Mapped[str] = mapped_column(String(20))
    mass_sigma_kg: Mapped[float | None] = mapped_column(default=None)
    volume_m3: Mapped[float]
    volume_source: Mapped[str] = mapped_column(String(20))
    volume_sigma_m3: Mapped[float | None] = mapped_column(default=None)
    cb_offset_x_m: Mapped[float | None] = mapped_column(default=None)
    cb_offset_y_m: Mapped[float | None] = mapped_column(default=None)
    cb_offset_z_m: Mapped[float | None] = mapped_column(default=None)
    compression: Mapped[list[list[float]] | None] = mapped_column(JSON, default=None)
    shape_sha256: Mapped[str | None] = mapped_column(String(64), default=None)
    mesh_sha256: Mapped[str | None] = mapped_column(String(64), default=None)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)


class Material(Base):
    """Material con su densidad, para crear componentes a partir de su volumen."""

    __tablename__ = "material"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    density_kg_m3: Mapped[float]
    displacement_type: Mapped[str] = mapped_column(String(20))
    density_source: Mapped[str] = mapped_column(String(20))
    compression: Mapped[list[list[float]] | None] = mapped_column(JSON, default=None)
    notes: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)


class EnvironmentPreset(Base):
    __tablename__ = "environment"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    water_density_kg_m3: Mapped[float]
    gravity_m_s2: Mapped[float]
    notes: Mapped[str] = mapped_column(Text, default="")


class AuditEvent(Base):
    __tablename__ = "audit_event"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    user: Mapped[str] = mapped_column(String(100), default="")
    entity: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[int]
    configuration_id: Mapped[int | None] = mapped_column(index=True, default=None)
    rov_id: Mapped[int | None] = mapped_column(index=True, default=None)
    """ROV al que pertenece lo cambiado (para su línea temporal). Sin clave foránea, como
    `configuration_id`: el historial sigue aunque se borre lo que describe."""
    action: Mapped[str] = mapped_column(String(20))
    diff: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Role(StrEnum):
    ADMIN = "admin"  # todo, incluida la gestión de usuarios
    EDITOR = "editor"  # crea y modifica ROV, configuraciones y componentes
    VIEWER = "viewer"  # solo consulta


class User(Base):
    __tablename__ = "user_account"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(String(16), default=Role.EDITOR)
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(default=None)

    sessions: Mapped[list[UserSession]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class UserSession(Base):
    """Sesión iniciada. Solo se guarda el SHA-256 del token; el token va en la cookie."""

    __tablename__ = "user_session"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime]
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow)

    user: Mapped[User] = relationship(back_populates="sessions")


class TestSession(Base):
    """Un ensayo de una configuración (que queda congelada). Spec §2.8 y §5.3."""

    __tablename__ = "test_session"
    __test__ = False  # que pytest no la tome por una clase de pruebas

    id: Mapped[int] = mapped_column(primary_key=True)
    configuration_id: Mapped[int] = mapped_column(
        ForeignKey("configuration.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    performed_at: Mapped[datetime]
    operator: Mapped[str] = mapped_column(String(100), default="")
    location: Mapped[str] = mapped_column(String(200), default="")
    water_density_kg_m3: Mapped[float]
    water_density_sigma_kg_m3: Mapped[float | None] = mapped_column(default=None)
    water_temperature_c: Mapped[float | None] = mapped_column(default=None)
    notes: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    """Huella de la configuración ensayada (debe seguir igual: está congelada)."""
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)

    configuration: Mapped[Configuration] = relationship()
    measurements: Mapped[list[MeasurementRow]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="(MeasurementRow.sort_order, MeasurementRow.id)",
    )
    attachments: Mapped[list[Attachment]] = relationship(
        cascade="all, delete-orphan", order_by="Attachment.id"
    )


class MeasurementRow(Base):
    """Una medición de un ensayo. `data` depende de `kind` (ver `api.tests.MeasurementData`)."""

    __tablename__ = "measurement"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("test_session.id", ondelete="CASCADE"), index=True
    )
    sort_order: Mapped[int] = mapped_column(default=0)
    kind: Mapped[str] = mapped_column(String(20))
    data: Mapped[dict[str, Any]]
    instrument: Mapped[str] = mapped_column(String(200), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    session: Mapped[TestSession] = relationship(back_populates="measurements")


class Attachment(Base):
    """Foto, vídeo o documento de un ensayo. El fichero se guarda una vez por contenido en
    `DATOS/attachments/<sha256[:2]>/<sha256>` (ver `db.attachments`)."""

    __tablename__ = "attachment"

    id: Mapped[int] = mapped_column(primary_key=True)
    test_session_id: Mapped[int] = mapped_column(
        ForeignKey("test_session.id", ondelete="CASCADE"), index=True
    )
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    mime: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int]
    caption: Mapped[str] = mapped_column(Text, default="")
    uploaded_by: Mapped[str] = mapped_column(String(100), default="")
    uploaded_at: Mapped[datetime] = mapped_column(default=utcnow)


class Report(Base):
    """Informe: copia completa y congelada de las entradas y los resultados de un cálculo.

    `content` contiene un `api.reports.ReportContent` en JSON. Se puede recalcular con el
    motor actual a partir de sus propias entradas para comprobar que da los mismos números,
    aunque se hayan borrado las configuraciones o el ensayo de los que salió.
    """

    __tablename__ = "report"

    id: Mapped[int] = mapped_column(primary_key=True)
    rov_id: Mapped[int] = mapped_column(ForeignKey("rov.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    notes: Mapped[str] = mapped_column(Text, default="")
    configuration_id: Mapped[int | None] = mapped_column(
        ForeignKey("configuration.id", ondelete="SET NULL"), index=True, default=None
    )
    test_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("test_session.id", ondelete="SET NULL"), index=True, default=None
    )
    engine_version: Mapped[str] = mapped_column(String(20))
    content_sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[dict[str, Any]]
    attachment_sha256s: Mapped[dict[str, Any]] = mapped_column(default=dict)
    """{"sha256": [...]}: ficheros adjuntos que el informe muestra (no se borran mientras
    exista el informe)."""
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class StepModel(Base):
    """Ensamblaje STEP de un ROV subido desde la web, con sus reglas (incremento 11).

    El fichero se guarda por contenido en la carpeta de adjuntos, como el CSV y el
    `.rovformas` que se generan a partir de él. Las reglas son el CSV de
    `rovlab importar-step --reglas`, para que se puedan usar igual desde la CLI.
    """

    __tablename__ = "step_model"

    id: Mapped[int] = mapped_column(primary_key=True)
    rov_id: Mapped[int] = mapped_column(ForeignKey("rov.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int]
    uploaded_by: Mapped[str] = mapped_column(String(100), default="")
    uploaded_at: Mapped[datetime] = mapped_column(default=utcnow)
    cad_model: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    """Componentes y piezas leídos del STEP (`cad.model.model_to_dict`); vacío hasta leerlo."""
    rules_text: Mapped[str] = mapped_column(Text, default="")
    axes: Mapped[str] = mapped_column(String(20), default="")
    origin_mm: Mapped[dict[str, Any]] = mapped_column(default=dict)
    """{"xyz": [x, y, z]}: origen del ROV en coordenadas del CAD, en mm."""
    options: Mapped[dict[str, Any]] = mapped_column(default=dict)
    """`cad.step_import.StepImportOptions.to_dict()`."""
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    result_csv_sha256: Mapped[str | None] = mapped_column(String(64), default=None)
    result_shapes_sha256: Mapped[str | None] = mapped_column(String(64), default=None)
    result_inputs_sha256: Mapped[str | None] = mapped_column(String(64), default=None)
    """Huella de las reglas, los ejes, el origen y las opciones con que se generó el resultado
    (si ya no coincide, el resultado está desfasado)."""
    result_summary: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    result_at: Mapped[datetime | None] = mapped_column(default=None)


class QuestionStatus(StrEnum):
    OPEN = "open"
    ANSWERED = "answered"
    RESOLVED = "resolved"


class Question(Base):
    """Pregunta para el técnico o el experto (incremento 12).

    Las de la especificación (Q2 a Q9) las crea la migración 0009; se pueden añadir más desde
    la web. `rov_id` vacío: pregunta general. Al responderla pasa a `answered`; `resolved`
    indica que la respuesta ya está aplicada en los datos o en la documentación.
    """

    __tablename__ = "question"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), default="")
    rov_id: Mapped[int | None] = mapped_column(
        ForeignKey("rov.id", ondelete="CASCADE"), index=True, default=None
    )
    text: Mapped[str] = mapped_column(Text)
    why: Mapped[str] = mapped_column(Text, default="")
    """Por qué importa: qué cálculo depende de la respuesta."""
    hint: Mapped[str] = mapped_column(Text, default="")
    """Dónde se aplica la respuesta en la aplicación."""
    status: Mapped[str] = mapped_column(String(20), default=QuestionStatus.OPEN.value)
    sort_order: Mapped[int] = mapped_column(default=0)
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)

    answers: Mapped[list[QuestionAnswer]] = relationship(
        back_populates="question",
        cascade="all, delete-orphan",
        order_by="QuestionAnswer.id",
    )


class QuestionAnswer(Base):
    __tablename__ = "question_answer"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("question.id", ondelete="CASCADE"), index=True
    )
    text: Mapped[str] = mapped_column(Text)
    answered_by: Mapped[str] = mapped_column(String(100), default="")
    answered_at: Mapped[datetime] = mapped_column(default=utcnow)

    question: Mapped[Question] = relationship(back_populates="answers")
