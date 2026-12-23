"""Preguntas para el técnico, con sus respuestas (incremento 12).

Crea las tablas y las preguntas abiertas de la especificación (Q2 a Q9, apartado 7).

Revisión: 0009
Anterior: 0008
Fecha: 2026-12-22 20:00:00
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (código, pregunta, por qué importa, dónde se aplica en la aplicación)
_QUESTIONS = (
    (
        "Q2",
        "Del ROV que tiene el problema en la popa (el 10inchRov), ¿qué datos tenéis hoy? "
        "¿Lista de piezas, pesos medidos, posiciones? ¿En qué formato (Excel, SolidWorks, papel)?",
        "Es el primer caso real: con él se comprueba que la herramienta da lo que se ve en el "
        "agua. Hoy el 63 % de su masa es estimada a partir de densidades.",
        "Los pesos medidos se meten en «Medir en taller» de la configuración.",
    ),
    (
        "Q3",
        "¿La popa se hunde estando sumergido o flotando en superficie? ¿Cuántos grados, más o "
        "menos? ¿Lleva puestos el lastre y la espuma de ahora?",
        "Con el modelo provisional, la herramienta calcula 11,6° de proa arriba y 5,1° de "
        "escora a estribor sumergido, y 0,8° y 4,9° flotando. Hay que compararlo con lo que se "
        "ve.",
        "Lo mejor es registrarlo como ensayo («Registrar ensayo», actitud sumergido).",
    ),
    (
        "Q4",
        "¿Qué medios de ensayo tenéis? ¿Tanque o piscina, báscula (¿cuál y con qué precisión?), "
        "célula de carga o dinamómetro, densímetro? ¿La IMU del ROV da el cabeceo y la escora "
        "de forma legible?",
        "Define qué ensayos se pueden hacer: pesar en aire, pesar sumergido, medir la actitud.",
        "La precisión de la báscula se usa en «Medir en taller».",
    ),
    (
        "Q5",
        "En SolidWorks, ¿dónde está el origen del ensamblaje y hacia dónde apunta cada eje? "
        "En el 10inchRov parece que Z va hacia proa, Y hacia arriba y X hacia babor: ¿es así? "
        "(Lo dudoso es el lado de babor.) ¿Todos los ensamblajes usan el mismo origen?",
        "Si el lado de babor está al revés, la escora calculada sale con el signo cambiado.",
        "Página del STEP, «Ejes y origen».",
    ),
    (
        "Q6",
        "¿Qué PC hará de servidor de la aplicación? ¿Está siempre encendido? ¿Hay un NAS u otro "
        "disco para duplicar las copias de seguridad?",
        "La aplicación se instala como servicio de Windows en ese PC y hace una copia diaria.",
        "Instalación del servicio (scripts\\servicio).",
    ),
    (
        "Q7",
        "¿Qué tolerancias buscáis en cada tipo de ROV? Flotabilidad neta deseada (por ejemplo, "
        "entre +50 y +300 g), cabeceo y escora admisibles y BG mínimo (separación vertical "
        "entre el centro de empuje y el de gravedad).",
        "Son los objetivos del solver de lastre. Ahora usa +0,05 a +0,30 kg y ±1°.",
        "Solver, «Objetivo» (se guarda por ROV).",
    ),
    (
        "Q8",
        "¿Qué plomos y qué espuma usáis para lastrar (tamaños o pesos de cada pieza)? ¿Dónde se "
        "pueden montar (coordenadas de cada punto)? ¿Qué piezas se pueden mover, y cuánto (por "
        "ejemplo, la batería dentro del POD)?",
        "El solver propone correcciones con esos plomos, puntos y movimientos. Ahora usa 50 g, "
        "0,25 L y puntos supuestos.",
        "Solver, «Puntos de montaje» y «Piezas movibles».",
    ),
    (
        "Q9",
        "¿A qué profundidad trabaja cada ROV? ¿Tenéis la curva de compresión de la espuma "
        "R-3318 (cuánto volumen o flotabilidad pierde con la profundidad)? ¿Habéis pesado alguna "
        "pieza impresa en PLA para saber su densidad real?",
        "Con la profundidad y la curva se calcula la flotabilidad a la profundidad de trabajo. "
        "La densidad del PLA decide la masa de las piezas impresas que no se han pesado.",
        "Ficha del ROV (profundidad de trabajo) y Biblioteca (materiales).",
    ),
)


def upgrade() -> None:
    question = op.create_table(
        "question",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("rov_id", sa.Integer(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("why", sa.Text(), nullable=False),
        sa.Column("hint", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["rov_id"], ["rov.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("question", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_question_rov_id"), ["rov_id"], unique=False)
    op.create_table(
        "question_answer",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("answered_by", sa.String(length=100), nullable=False),
        sa.Column("answered_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["question_id"], ["question.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("question_answer", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_question_answer_question_id"), ["question_id"], unique=False
        )
    now = datetime.now(UTC).replace(tzinfo=None)
    op.bulk_insert(
        question,
        [
            {
                "code": code,
                "rov_id": None,
                "text": text,
                "why": why,
                "hint": hint,
                "status": "open",
                "sort_order": i,
                "created_by": "especificación",
                "created_at": now,
                "updated_at": now,
            }
            for i, (code, text, why, hint) in enumerate(_QUESTIONS)
        ],
    )


def downgrade() -> None:
    with op.batch_alter_table("question_answer", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_question_answer_question_id"))
    op.drop_table("question_answer")
    with op.batch_alter_table("question", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_question_rov_id"))
    op.drop_table("question")
