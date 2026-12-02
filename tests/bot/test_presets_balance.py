"""Test /presets (buat cepat dari preset) dan /balance."""

from __future__ import annotations


from app.db import repository as repo

ED25519 = "ssh-ed25519 eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg= uji@local"


async def seed_preset(harness, *, name: str = "Server kecil", plan: str = "1xCPU-1GB", zone: str = "fi-hel1"):
    def _create():
        with harness.db.begin() as session:
            return repo.create_preset(
                session,
                {
                    "name": name,
                    "zone": zone,
                    "plan": plan,
                    "template_uuid": "01000000-0000-4000-9000-000000000001",
                    "template_title": "Debian GNU/Linux 12 (Bookworm)",
                    "storage_size_gb": 25,
                    "storage_tier": "maxiops",
                    "notes": "",
                    "created_by_kind": "web",
                    "created_by_id": "admin",
                },
            )

    import asyncio

    return await asyncio.to_thread(_create)


# ---------------------------------------------------------------------------
# Preset
# ---------------------------------------------------------------------------
async def test_presets_kosong_memberi_arahan(harness) -> None:
    await harness.send("/presets")
    text = harness.last_text()
    assert "Belum ada preset" in text
    assert "dashboard web" in text


async def test_presets_menampilkan_tombol(harness) -> None:
    await seed_preset(harness)
    await seed_preset(harness, name="Server besar", plan="2xCPU-4GB")
    await harness.send("/presets")
    labels = [label for row in harness.last_markup_rows() for label, _ in row]
    assert "Server kecil" in labels
    assert "Server besar" in labels
    assert all(len(row) <= 2 for row in harness.last_markup_rows())


async def test_preset_meminta_ssh_bila_key_default_kosong(harness) -> None:
    """Tanpa DEFAULT_SSH_PUBLIC_KEY, preset tidak boleh gagal dengan pesan menyesatkan."""
    preset = await seed_preset(harness)
    await harness.send("/presets")
    await harness.click(f"act:preset:{preset.id}")
    assert "Hostname" in harness.last_text()

    await harness.send("cepat-1.example.com")
    assert "SSH public key" in harness.last_text()
    assert harness.service.dry_state.count_active() == 0


async def test_preset_alur_lengkap_dengan_ssh_dikirim(harness) -> None:
    preset = await seed_preset(harness)
    await harness.send("/presets")
    await harness.click(f"act:preset:{preset.id}")
    await harness.send("cepat-1.example.com")
    await harness.send(ED25519)

    text = harness.last_text()
    assert "Ringkasan pembuatan VPS" in text
    assert "cepat-1.example.com" in text
    assert "USD 7,50" in text  # 25 GB: 2.40 + 3.60 + 1.50
    labels = [label for row in harness.last_markup_rows() for label, _ in row]
    assert "Konfirmasi dan buat" in labels

    await harness.click("act:create:confirm")
    assert "VPS siap dipakai" in harness.last_text()
    assert harness.service.dry_state.count_active() == 1


async def test_preset_langsung_ringkasan_bila_key_default_tersedia(harness) -> None:
    harness.use_settings(
        harness.service.settings.model_copy(update={"default_ssh_public_key": ED25519})
    )
    preset = await seed_preset(harness)
    await harness.send("/presets")
    await harness.click(f"act:preset:{preset.id}")
    await harness.send("cepat-2.example.com")

    assert "Ringkasan pembuatan VPS" in harness.last_text()
    assert "1 SSH key" in harness.last_text()


async def test_preset_via_password_sementara(harness) -> None:
    preset = await seed_preset(harness)
    await harness.send("/presets")
    await harness.click(f"act:preset:{preset.id}")
    await harness.send("cepat-3.example.com")
    await harness.click("act:ssh:password")

    assert "Ringkasan pembuatan VPS" in harness.last_text()
    assert "password sementara" in harness.last_text()


async def test_preset_kedaluwarsa_menjelaskan_penyebab(harness) -> None:
    preset = await seed_preset(harness, plan="LEGACY-1xCPU-2GB")
    await harness.send("/presets")
    await harness.click(f"act:preset:{preset.id}")
    await harness.send("lama-1.example.com")

    text = harness.last_text()
    assert "tidak bisa dipakai" in text
    assert "Perbarui preset" in text
    assert harness.service.dry_state.count_active() == 0


async def test_preset_hostname_tidak_valid(harness) -> None:
    preset = await seed_preset(harness)
    await harness.send("/presets")
    await harness.click(f"act:preset:{preset.id}")
    await harness.send("host_tidak_valid")
    assert "Tidak berhasil" in harness.last_text()
    assert harness.service.dry_state.count_active() == 0


async def test_preset_tombol_kembali_ke_daftar(harness) -> None:
    preset = await seed_preset(harness)
    await harness.send("/presets")
    await harness.click(f"act:preset:{preset.id}")
    await harness.click("act:back:presets")
    labels = [label for row in harness.last_markup_rows() for label, _ in row]
    assert "Server kecil" in labels


# ---------------------------------------------------------------------------
# Balance
# ---------------------------------------------------------------------------
async def test_balance_menampilkan_status_saldo_tanpa_nominal(harness) -> None:
    """Saldo tidak ditampilkan sebagai nominal (keputusan produk)."""
    await harness.send("/balance")
    text = harness.last_text()
    assert "Saldo" in text
    assert "USD 42,50" not in text
    assert "cukup" in text
    assert "VPS      : <code>0/5</code>" in text
    assert "64 vCPU" in text
    assert "contoh-user" in text


async def test_balance_lewat_tombol(harness) -> None:
    await harness.send("/start")
    harness.reset_output()
    await harness.click("act:balance")
    assert "Saldo" in harness.last_text()
