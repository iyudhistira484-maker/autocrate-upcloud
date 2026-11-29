"""Parsing & validasi form HTML → objek domain.

Form HTML selalu mengirim string; modul ini satu-satunya tempat yang mengubah
string menjadi `ServerSpec`, dan mengembalikan error per-field agar template
bisa menandai input yang salah.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.config import Settings
from app.core.errors import ValidationError
from app.core.validation import validate_hostname, validate_ssh_public_keys, validate_storage_size
from app.upcloud.service import ServerSpec, UpCloudService


@dataclass
class ServerFormErrors:
    hostname: str = ""
    zone: str = ""
    plan: str = ""
    template_uuid: str = ""
    storage_size_gb: str = ""
    ssh_public_keys: str = ""
    general: str = ""

    @property
    def any(self) -> bool:
        return any(
            [
                self.hostname,
                self.zone,
                self.plan,
                self.template_uuid,
                self.storage_size_gb,
                self.ssh_public_keys,
                self.general,
            ]
        )

    def summary(self) -> str:
        return self.general or next(
            (value for value in self.as_list() if value),
            "",
        )

    def as_list(self) -> list[str]:
        return [
            self.hostname,
            self.zone,
            self.plan,
            self.template_uuid,
            self.storage_size_gb,
            self.ssh_public_keys,
            self.general,
        ]


@dataclass
class ParsedServerForm:
    spec: ServerSpec
    template_title: str
    use_default_key: bool = False


def _bool(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "on", "yes"}


async def parse_server_form(
    raw: dict[str, str],
    service: UpCloudService,
    *,
    default_ssh_keys: tuple[str, ...] = (),
) -> ParsedServerForm:
    """Ubah input form menjadi `ServerSpec` tervalidasi terhadap data API."""
    errors = ServerFormErrors()

    hostname = raw.get("hostname", "")
    try:
        hostname = validate_hostname(hostname)
    except ValidationError as error:
        errors.hostname = error.message
        raise ValidationError(error.message, field="hostname") from None

    zone = raw.get("zone", "").strip()
    plan = raw.get("plan", "").strip()
    template_uuid = raw.get("template_uuid", "").strip()

    if not zone:
        raise ValidationError("Pilih zone.", field="zone")
    if not plan:
        raise ValidationError("Pilih plan.", field="plan")
    if not template_uuid:
        raise ValidationError("Pilih sistem operasi.", field="template_uuid")

    zones = [item.id for item in await service.list_zones() if item.public]
    if zone not in zones:
        raise ValidationError(
            "Zone tidak tersedia di akun ini.",
            field="zone",
        )

    plans = {item.name for item in await service.list_plans() if item.current_offering}
    if plan not in plans:
        raise ValidationError(
            "Plan tidak sedang ditawarkan. Pilih plan lain dari daftar.",
            field="plan",
        )

    templates = await service.list_templates()
    template = next((item for item in templates if item.uuid == template_uuid), None)
    if template is None:
        raise ValidationError(
            "Template OS tidak ditemukan. Muat ulang halaman lalu pilih ulang.",
            field="template_uuid",
        )

    minimum = max(template.size_gb, 10)
    try:
        size = validate_storage_size(raw.get("storage_size_gb", ""), minimum=minimum)
    except ValidationError as error:
        raise ValidationError(error.message, field="storage_size_gb") from None

    login_mode = raw.get("login_mode", "ssh")
    ssh_text = raw.get("ssh_public_keys", "")
    use_default = login_mode == "default"
    create_password = login_mode == "password"

    if use_default and not default_ssh_keys:
        raise ValidationError(
            "DEFAULT_SSH_PUBLIC_KEY belum diatur di .env.",
            field="ssh_public_keys",
        )

    try:
        keys = validate_ssh_public_keys(ssh_text.splitlines()) if not use_default else ()
    except ValidationError as error:
        raise ValidationError(error.message, field="ssh_public_keys") from None

    if use_default:
        keys = validate_ssh_public_keys(list(default_ssh_keys))
    if not create_password and not keys:
        raise ValidationError(
            "Isi SSH public key, pilih key default, atau pilih password sementara.",
            field="ssh_public_keys",
        )

    try:
        spec = await service.resolve_spec(
            hostname=hostname,
            zone=zone,
            plan=plan,
            template_uuid=template_uuid,
            storage_size_gb=size,
            ssh_public_keys=keys,
            create_password=create_password,
        )
    except ValidationError as error:
        raise ValidationError(error.message, field=error.field or "general") from None

    return ParsedServerForm(
        spec=spec,
        template_title=template.title,
        use_default_key=use_default,
    )


@dataclass
class PresetFormErrors:
    name: str = ""
    zone: str = ""
    plan: str = ""
    template_uuid: str = ""
    storage_size_gb: str = ""
    notes: str = ""

    @property
    def any(self) -> bool:
        return any([self.name, self.zone, self.plan, self.template_uuid, self.storage_size_gb, self.notes])


@dataclass
class ParsedPreset:
    values: dict[str, str] = field(default_factory=dict)
    template_title: str = ""
    storage_tier: str = "maxiops"


async def parse_preset_form(raw: dict[str, str], service: UpCloudService) -> ParsedPreset:
    from app.core.validation import validate_preset_name

    name = validate_preset_name(raw.get("name", ""))

    zone = raw.get("zone", "").strip()
    zones = [item.id for item in await service.list_zones() if item.public]
    if zone not in zones:
        raise ValidationError("Pilih zone yang tersedia.", field="zone")

    plan_name = raw.get("plan", "").strip()
    plans = {item.name: item for item in await service.list_plans() if item.current_offering}
    plan = plans.get(plan_name)
    if plan is None:
        raise ValidationError("Pilih plan yang sedang ditawarkan.", field="plan")

    template_uuid = raw.get("template_uuid", "").strip()
    templates = await service.list_templates()
    template = next((item for item in templates if item.uuid == template_uuid), None)
    if template is None:
        raise ValidationError("Pilih sistem operasi dari daftar.", field="template_uuid")

    minimum = max(template.size_gb, 10)
    size = validate_storage_size(raw.get("storage_size_gb", ""), minimum=minimum)

    notes = raw.get("notes", "").strip()
    if len(notes) > 280:
        raise ValidationError("Catatan maksimal 280 karakter.", field="notes")

    return ParsedPreset(
        values={
            "name": name,
            "zone": zone,
            "plan": plan.name,
            "template_uuid": template.uuid,
            "template_title": template.title,
            "storage_size_gb": str(size),
            "storage_tier": plan.storage_tier or "maxiops",
            "notes": notes,
        },
        template_title=template.title,
        storage_tier=plan.storage_tier or "maxiops",
    )


def settings_from_request(request) -> Settings:  # pragma: no cover - pemakaian template
    return request.app.state.settings
