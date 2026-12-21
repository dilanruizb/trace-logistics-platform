"""Flask CLI: ``flask seed demo``, ``flask users create-admin``, ``flask mongo init-indexes``,
``flask inventory check``, ``flask audit publish|reconcile|verify|stats``."""

from __future__ import annotations

import functools
import json
import os
import uuid

import click
import sqlalchemy as sa
from flask import Flask, current_app
from flask.cli import AppGroup


class AuditedGroup(AppGroup):
    """``AppGroup`` whose commands run with the audit context ``source=CLI`` / ``actor=SYSTEM``:
    every change they make is attributed by the audit triggers (seeds included)."""

    def command(self, *args, **kwargs):  # type: ignore[override]
        decorator = super().command(*args, **kwargs)

        def wrap(func):
            @functools.wraps(func)
            def audited(*a, **k):
                from app.core.audit_context import set_cli_context

                set_cli_context()
                return func(*a, **k)

            return decorator(audited)

        return wrap


seed_cli = AuditedGroup("seed", help="Datos de demostración (nunca en producción).")
users_cli = AuditedGroup("users", help="Administración de usuarios.")
mongo_cli = AuditedGroup("mongo", help="Mantenimiento de MongoDB.")
inventory_cli = AuditedGroup("inventory", help="Controles de inventario.")
notifications_cli = AuditedGroup(
    "notifications", help="Notificaciones: procesamiento del outbox (email y webhooks)."
)
audit_cli = AuditedGroup(
    "audit", help="Auditoría: publicación a MongoDB, verificación, estadísticas."
)


@seed_cli.command("demo")
def seed_demo_command() -> None:
    """Crea clientes, usuarios, roles, catálogo y depósitos de demo (idempotente; sin stock)."""
    if current_app.config["APP_ENV"] == "production":
        raise click.ClickException("El seed de demo está deshabilitado en producción.")
    password = current_app.config.get("SEED_DEMO_PASSWORD")
    if not password:
        raise click.ClickException("Defina SEED_DEMO_PASSWORD.")
    from app.seeds import seed_catalog_demo, seed_demo, seed_warehouses_demo

    created = seed_demo(password)
    created.update(seed_catalog_demo())
    created.update(seed_warehouses_demo())
    click.echo(
        "Seed demo aplicado: " + ", ".join(f"{key}={value}" for key, value in created.items())
    )


@users_cli.command("create-admin")
@click.option("--email", required=True, help="Email del administrador.")
@click.option("--first-name", default="Administrador", show_default=True)
@click.option("--last-name", default="TRACE", show_default=True)
@click.password_option("--password", prompt="Contraseña", confirmation_prompt=True)
def create_admin_command(email: str, first_name: str, last_name: str, password: str) -> None:
    """Crea un usuario interno con rol SUPER_ADMIN global."""
    from app.core.events import EventStore
    from app.core.security.passwords import hash_password, password_policy_errors
    from app.extensions import db
    from app.modules.auth.services import normalize_email
    from app.modules.users.models import Role, User, UserRole

    email = normalize_email(email)
    if "@" not in email or len(email) > 254:
        raise click.ClickException("Email inválido.")
    errors = password_policy_errors(password)
    if errors:
        raise click.ClickException(" ".join(errors))
    if db.session.scalar(sa.select(User.id).where(User.email == email)) is not None:
        raise click.ClickException("Ya existe un usuario con ese email.")
    role = db.session.scalar(sa.select(Role).where(Role.name == "SUPER_ADMIN"))
    if role is None:
        raise click.ClickException("No existe el rol SUPER_ADMIN (¿aplicó las migraciones?).")

    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(password),
        first_name=first_name.strip() or "Administrador",
        last_name=last_name.strip() or "TRACE",
        is_active=True,
        is_verified=True,
    )
    db.session.add(user)
    db.session.flush()
    db.session.add(UserRole(user_id=user.id, role_id=role.id, customer_id=None))
    db.session.commit()
    EventStore.record(
        "user.created", payload={"user_id": user.id, "email": email, "source": "cli_create_admin"}
    )
    click.echo(f"Administrador creado: {email} ({user.id})")


@mongo_cli.command("init-indexes")
def init_indexes_command() -> None:
    """Crea los índices de las colecciones de eventos e integraciones."""
    from app.core.events import ensure_indexes

    try:
        created = ensure_indexes()
    except Exception as exc:
        raise click.ClickException(f"No se pudieron crear los índices: {exc}") from exc
    for collection, names in created.items():
        click.echo(f"{collection}: {', '.join(names)}")


@inventory_cli.command("check")
def inventory_check_command() -> None:
    """Verifica que cada saldo coincida con la suma de sus movimientos (y lo reservado con las
    reservas activas). Sale con código 1 si encuentra diferencias."""
    import json

    from app.modules.inventory.services import check_consistency

    differences = check_consistency()
    if not differences:
        click.echo("Inventario consistente: saldos = movimientos; reservado = reservas activas.")
        return
    for difference in differences:
        click.echo(json.dumps(difference, ensure_ascii=False))
    raise click.ClickException(f"{len(differences)} diferencia(s) de inventario.")


@audit_cli.command("publish")
@click.option("--batch", default=500, show_default=True, type=click.IntRange(1, 5000))
@click.option(
    "--max-batches", default=None, type=click.IntRange(1), help="Tope de lotes (opcional)."
)
def audit_publish_command(batch: int, max_batches: int | None) -> None:
    """Publica audit_log a MongoDB (colección audit_events) desde la marca de agua.

    Idempotente (upsert por audit_id), solo filas con más de 30 s de antigüedad; la marca avanza
    únicamente después de que Mongo confirma el lote. Sale con código 1 si Mongo falla."""
    from app.modules.audit import publication

    try:
        result = publication.publish(batch, max_batches)
    except publication.PublicationError as exc:
        raise click.ClickException(f"Publicación interrumpida (la marca no avanzó): {exc}") from exc
    if result.skipped_locked:
        click.echo("Otro publicador está en curso; no se hizo nada.")
        return
    click.echo(
        f"Publicadas {result.published} fila(s) en {result.batches} lote(s); "
        f"marca de agua = {result.last_audit_id}."
        + (
            " Quedan filas recientes (<30 s) para la próxima corrida."
            if result.pending_young
            else ""
        )
    )


@audit_cli.command("reconcile")
@click.option("--from-id", required=True, type=click.IntRange(1), help="Primer id de audit_log.")
@click.option("--to-id", required=True, type=click.IntRange(1), help="Último id de audit_log.")
@click.option("--batch", default=500, show_default=True, type=click.IntRange(1, 5000))
def audit_reconcile_command(from_id: int, to_id: int, batch: int) -> None:
    """Compara un rango de ids con MongoDB y republica lo que falta o difiere (idempotente)."""
    from app.modules.audit import publication

    if from_id > to_id:
        raise click.ClickException("--from-id no puede ser mayor que --to-id.")
    try:
        result = publication.reconcile(from_id, to_id, batch)
    except publication.PublicationError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(
        f"Revisadas {result.checked}; faltantes {result.missing}; con hash distinto "
        f"{result.mismatched}; republicadas {result.republished}."
    )


@audit_cli.command("verify")
@click.option("--entity-type", default=None, help="Tipo de entidad (tabla).")
@click.option("--entity-id", default=None, type=click.UUID, help="Id de la entidad.")
@click.option("--last", default=1000, show_default=True, type=click.IntRange(1, 1_000_000))
def audit_verify_command(entity_type: str | None, entity_id: uuid.UUID | None, last: int) -> None:
    """Verifica la cadena de hashes (de una entidad o de las últimas N filas).
    Sale con código 1 si detecta alteraciones."""
    from app.modules.audit.services import verify_chain

    if (entity_type is None) != (entity_id is None):
        raise click.ClickException("Indique --entity-type y --entity-id juntos.")
    result = verify_chain(entity_type=entity_type, entity_id=entity_id, last=last)
    click.echo(json.dumps(result, ensure_ascii=False, default=str))
    if not result["ok"]:
        raise click.ClickException("Se detectaron alteraciones en el registro de auditoría.")


@audit_cli.command("stats")
def audit_stats_command() -> None:
    """Muestra totales de audit_log, marca de agua, pendientes y documentos en MongoDB."""
    from app.modules.audit.publication import stats

    click.echo(json.dumps(stats(), ensure_ascii=False, indent=2, default=str))


@notifications_cli.command("dispatch")
@click.option(
    "--once", "mode", flag_value="once", default=True, help="Una ronda y salir (defecto)."
)
@click.option("--loop", "mode", flag_value="loop", help="Procesar en bucle hasta SIGTERM/SIGINT.")
def notifications_dispatch_command(mode: str) -> None:
    """Procesa el outbox: genera notificaciones, envía emails (SMTP) y webhooks con reintentos.

    Idempotente y seguro con varios workers (FOR UPDATE SKIP LOCKED). Con --loop duerme
    NOTIFY_POLL_SECONDS entre rondas y termina limpio con SIGTERM/SIGINT."""
    import signal
    import threading
    from pathlib import Path

    from app.extensions import db
    from app.modules.notifications.dispatcher import process_batch

    stop = threading.Event()
    heartbeat = os.environ.get("NOTIFY_HEARTBEAT_FILE")

    def _round() -> None:
        try:
            result = process_batch()
        except Exception:
            db.session.rollback()
            current_app.logger.exception("Notification dispatch round failed")
            if mode == "once":
                raise click.ClickException("La ronda de notificaciones falló (ver logs).") from None
            return
        finally:
            db.session.remove()
        if mode == "once" or any(v for step in result.values() for v in step.values()):
            click.echo(json.dumps(result, ensure_ascii=False))
        if heartbeat:
            try:
                Path(heartbeat).touch()
            except OSError:
                current_app.logger.warning("Heartbeat file not writable")

    if mode == "once":
        _round()
        return
    previous = {
        sig: signal.signal(sig, lambda *_: stop.set()) for sig in (signal.SIGTERM, signal.SIGINT)
    }
    try:
        while not stop.is_set():
            _round()
            stop.wait(current_app.config["NOTIFY_POLL_SECONDS"])
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    click.echo("Dispatcher detenido.")


def _enable_migration_audit(app: Flask) -> None:
    """``flask db ...`` (Alembic opens its own connections): audit source MIGRATION."""
    group = app.cli.commands.get("db")
    if group is None or getattr(group, "_trace_audit_wrapped", False):
        return
    original = group.callback

    @functools.wraps(original)
    def callback(*args, **kwargs):
        from app.core.audit_context import enable_migration_mode
        from app.extensions import db

        with app.app_context():
            enable_migration_mode(db.engine)
        return original(*args, **kwargs)

    group.callback = callback
    group._trace_audit_wrapped = True  # type: ignore[attr-defined]


def register_cli(app: Flask) -> None:
    app.cli.add_command(seed_cli)
    app.cli.add_command(users_cli)
    app.cli.add_command(mongo_cli)
    app.cli.add_command(inventory_cli)
    app.cli.add_command(audit_cli)
    app.cli.add_command(notifications_cli)
    _enable_migration_audit(app)
