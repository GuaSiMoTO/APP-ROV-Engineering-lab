"""Modelo de datos persistente (SQLAlchemy 2). Todo en unidades SI.

Los resultados no se guardan: se recalculan al momento desde estas tablas.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, ClassVar

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict[Any, Any]] = {dict[str, Any]: JSON}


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
    action: Mapped[str] = mapped_column(String(20))
    diff: Mapped[dict[str, Any]] = mapped_column(default=dict)
