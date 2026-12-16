"""Flask CLI: ``flask seed demo``, ``flask users create-admin``, ``flask mongo init-indexes``,
``flask inventory check``."""

from __future__ import annotations

import uuid

import click
import sqlalchemy as sa
from flask import Flask, current_app
from flask.cli import AppGroup

seed_cli = AppGroup("seed", help="Datos de demostración (nunca en producción).")
users_cli = AppGroup("users", help="Administración de usuarios.")
mongo_cli = AppGroup("mongo", help="Mantenimiento de MongoDB.")
inventory_cli = AppGroup("inventory", help="Controles de inventario.")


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


def register_cli(app: Flask) -> None:
    app.cli.add_command(seed_cli)
    app.cli.add_command(users_cli)
    app.cli.add_command(mongo_cli)
    app.cli.add_command(inventory_cli)
