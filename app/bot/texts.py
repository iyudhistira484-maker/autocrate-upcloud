"""Semua teks bot di satu tempat.

Aturan (lihat docs/ARCHITECTURE.md §6):
- Bahasa Indonesia, ringkas, lugas.
- Data teknis di dalam `<code>` (monospace).
- Tanpa emoji dekoratif.
- `parse_mode=HTML`; semua nilai dinamis di-escape dengan `html.escape`.
"""

from __future__ import annotations

from html import escape

from app.core.formatting import format_currency, format_datetime, format_memory, status_label
from app.upcloud.models import AccountInfo, ServerDetail, ServerSummary
from app.upcloud.service import CostEstimate

WELCOME = (
    "<b>PiuVps</b>\n"
    "Panel VPS UpCloud lewat chat.\n\n"
    "Pilih dari menu di bawah, atau ketik perintah:\n"
    "<code>/create</code>  buat VPS baru\n"
    "<code>/list</code>    daftar &amp; kelola VPS\n"
    "<code>/balance</code> ringkasan akun\n"
    "<code>/presets</code> buat cepat dari preset\n"
    "<code>/akun</code>    ganti akun UpCloud\n"
    "<code>/help</code>    panduan lengkap"
)

# Caption `/start`: lebih pendek karena ditemani banner.
WELCOME_CAPTION = (
    "<b>PiuVps</b> · panel VPS UpCloud\n\n"
    "Semua dari chat: buat, pantau, dan hapus VPS.\n"
    "Pilih tombol di bawah untuk mulai."
)

HELP = (
    "<b>Bantuan</b>\n\n"
    "<b>/create</b>\n"
    "Wizard pembuatan: zone, plan, OS, storage, hostname, SSH key, ringkasan biaya, konfirmasi.\n\n"
    "<b>/list</b>\n"
    "Daftar VPS beserta status. Pilih satu untuk detail, start, stop, restart, atau hapus.\n\n"
    "<b>/balance</b>\n"
    "Saldo kredit dan batas resource akun.\n\n"
    "<b>/presets</b>\n"
    "Buat VPS cepat dari preset konfigurasi. Konfirmasi tetap diminta.\n\n"
    "<b>/diagnosa</b>\n"
    "Periksa data UpCloud yang dipakai wizard: jumlah zone, plan, template, "
    "dan zone yang tidak punya data harga. Pakai ini bila pembuatan VPS gagal.\n\n"
    "<b>/ujizona ya</b>\n"
    "Uji zone mana yang diizinkan untuk akun Anda (khusus akun trial). "
    "Tidak membuat VPS.\n\n"
    "<b>/akun</b>\n"
    "Pilih akun UpCloud untuk percakapan ini. Pilihan disimpan per chat dan "
    "dipakai semua perintah; data antar akun tidak pernah tercampur.\n\n"
    "<b>Catatan</b>\n"
    "Tombol Kembali dan Batal tersedia di setiap langkah. "
    "Password awal hanya ditampilkan sekali dan tidak disimpan."
)

DENIED = "Akses ditolak. Akun Telegram ini tidak terdaftar sebagai pengguna panel."

CANCELLED = "Dibatalkan. Tidak ada perubahan yang dilakukan."
BACK_TO_MENU = "Kembali ke menu. Pilih tindakan berikutnya."
SESSION_EXPIRED = "Sesi percakapan berakhir. Mulai lagi dengan /create."

HELP_HINT = "Ketik /help untuk melihat perintah."


def dry_run_notice(enabled: bool) -> str:
    return "<b>Mode DRY_RUN aktif</b>\nTidak ada server nyata yang dibuat atau diubah." if enabled else ""


def zones_menu() -> str:
    return "\n".join(
        [
            "<b>Pilih zone</b>",
            "Zone menentukan lokasi fisik server. Daftar dimuat dari UpCloud.",
        ]
    )


def plan_menu(zone: str, *, cheapest_hint: str | None) -> str:
    lines = [
        "<b>Pilih plan</b>",
        f"Zone: <code>{escape(zone)}</code>",
        "Angka pada tombol: vCPU dan memori.",
    ]
    if cheapest_hint:
        lines.append(f"Estimasi termurah: <code>{escape(cheapest_hint)}</code> per bulan.")
    return "\n".join(lines)


def os_menu(zone: str) -> str:
    return "\n".join(["<b>Pilih sistem operasi</b>", f"Zone: <code>{escape(zone)}</code>"])




def storage_prompt(current_gb: int, minimum_gb: int) -> str:
    return "\n".join(
        [
            "<b>Ukuran storage</b>",
            f"Ukuran template: <code>{current_gb} GB</code>",
            f"Minimum: <code>{minimum_gb} GB</code>",
            "Ketik ukuran dalam GB (angka bulat), atau tekan Lanjut untuk memakai ukuran template.",
        ]
    )


def hostname_prompt() -> str:
    return "\n".join(
        [
            "<b>Hostname</b>",
            "Contoh: <code>app-1.example.com</code>",
            "Huruf kecil, angka, titik, dan tanda hubung. Maksimal 253 karakter.",
        ]
    )


def ssh_prompt(has_default_key: bool) -> str:
    lines = [
        "<b>SSH public key</b>",
        "Kirim satu atau beberapa baris key, contoh:",
        "<code>ssh-ed25519 AAAAC3Nza... nama@laptop</code>",
    ]
    if has_default_key:
        lines.append("Tekan Pakai key default untuk memakai DEFAULT_SSH_PUBLIC_KEY.")
    lines.append("Alternatif: tekan Buat password sementara (ditampilkan sekali).")
    return "\n".join(lines)


def cost_breakdown(estimate: CostEstimate) -> str:
    if not estimate.available:
        lines = ["<b>Estimasi biaya</b>", "Tidak tersedia."]
        if estimate.unavailable_reason:
            lines.append(escape(estimate.unavailable_reason))
        return "\n".join(lines)
    lines = ["<b>Estimasi biaya</b>"]
    for line in estimate.lines:
        lines.append(f"{escape(line.label)}: <code>{format_currency(line.amount_monthly, estimate.currency)}</code>")
    lines.append(f"<b>Total per bulan</b>: <code>{format_currency(estimate.monthly_total, estimate.currency)}</code>")
    lines.append("Estimasi dari /price UpCloud, bukan tagihan final.")
    return "\n".join(lines)


def summary(
    *,
    hostname: str,
    zone: str,
    plan: str,
    os_title: str,
    storage_gb: int,
    ssh_count: int,
    estimate: CostEstimate,
    dry_run: bool,
) -> str:
    key_info = f"{ssh_count} SSH key" if ssh_count else "password sementara"
    lines = [
        "<b>Ringkasan pembuatan VPS</b>",
        "",
        f"Hostname : <code>{escape(hostname)}</code>",
        f"Zone     : <code>{escape(zone)}</code>",
        f"Plan     : <code>{escape(plan)}</code>",
        f"OS       : {escape(os_title)}",
        f"Storage  : <code>{storage_gb} GB</code>",
        f"Login    : {escape(key_info)}",
        "",
        cost_breakdown(estimate),
    ]
    if dry_run:
        lines += ["", dry_run_notice(True)]
    return "\n".join(lines)


def server_line(server: ServerSummary) -> str:
    return f"<code>{escape(server.uuid[:8])}</code> {escape(server.title)} · {status_label(server.state)}"


def server_list(
    servers: list[ServerSummary],
    active: int,
    maximum: int,
    *,
    page: int = 0,
    per_page: int = 6,
) -> str:
    if not servers:
        return "\n".join(
            [
                "<b>Daftar VPS</b>",
                "Belum ada VPS di akun ini.",
                "Buat dengan /create.",
            ]
        )
    total_pages = max(1, (len(servers) + per_page - 1) // per_page)
    page = min(max(page, 0), total_pages - 1)
    start = page * per_page
    chunk = servers[start : start + per_page]
    lines = ["<b>Daftar VPS</b>", f"Terpakai: <code>{active}/{maximum}</code>", ""]
    if total_pages > 1:
        lines.append(f"Halaman <code>{page + 1}/{total_pages}</code> · {len(servers)} VPS")
        lines.append("")
    for server in chunk:
        lines.append(
            f"{escape(server.title)} · {status_label(server.state)}\n"
            f"<code>{escape(server.uuid)}</code>"
        )
    return "\n".join(lines)


def server_detail(server: ServerDetail, *, created_by: str | None = None) -> str:
    ipv4 = server.public_ipv4 or "belum tersedia"
    ipv6 = server.public_ipv6
    lines = [
        f"<b>{escape(server.title)}</b>",
        f"Status   : {status_label(server.state)}",
        f"Hostname : <code>{escape(server.hostname)}</code>",
        f"UUID     : <code>{escape(server.uuid)}</code>",
        f"Zone     : <code>{escape(server.zone)}</code>",
        f"Plan     : <code>{escape(server.plan)}</code>",
        f"Resource : <code>{server.core_number} vCPU / {format_memory(server.memory_mb)}</code>",
        f"Storage  : <code>{server.primary_disk_gb} GB</code>",
        f"IPv4     : <code>{escape(ipv4)}</code>",
    ]
    if ipv6:
        lines.append(f"IPv6     : <code>{escape(ipv6)}</code>")
    lines.append(f"Dibuat   : {format_datetime(server.created_at)}")
    if created_by:
        lines.append(f"Pemilik  : {escape(created_by)}")
    if server.state == "error":
        lines.append("")
        lines.append("Status error: periksa hub.upcloud.com sebelum menjalankan aksi lain.")
    return "\n".join(lines)


def login_instructions(server: ServerDetail, *, username: str, password: str | None) -> str:
    ip = server.primary_ip or "belum tersedia"
    lines = [
        "<b>VPS siap dipakai</b>",
        f"Hostname : <code>{escape(server.hostname)}</code>",
        f"IP       : <code>{escape(ip)}</code>",
        f"UUID     : <code>{escape(server.uuid)}</code>",
        "",
        "Masuk lewat SSH:",
        f"<code>ssh {escape(username)}@{escape(ip)}</code>",
    ]
    if password:
        lines += [
            "",
            "Password sementara (hanya ditampilkan sekali):",
            f"<code>{escape(password)}</code>",
            "Segera ganti setelah login pertama. Password ini tidak disimpan.",
        ]
    else:
        lines += ["", "Login memakai SSH key yang kamu kirim."]
    return "\n".join(lines)


def creation_progress(username: str, elapsed: float, state: str) -> str:
    from app.core.formatting import format_duration

    lines = [
        "<b>Membuat VPS</b>",
        f"Langkah : <code>{escape(username)}</code>",
        f"Status  : <code>{escape(state or 'menunggu')}</code>",
        f"Waktu   : {format_duration(elapsed)}",
        "",
        "Menunggu status <code>started</code>. Jangan tutup percakapan.",
    ]
    return "\n".join(lines)


def deletion_progress(hostname: str, state: str) -> str:
    return "\n".join(
        [
            "<b>Menghapus VPS</b>",
            f"Hostname : <code>{escape(hostname)}</code>",
            f"Status   : <code>{escape(state)}</code>",
            "",
            "Urutan: stop, tunggu stopped, lalu hapus server dan storage.",
        ]
    )


def deletion_confirm_prompt(server: ServerDetail) -> str:
    return "\n".join(
        [
            "<b>Hapus VPS</b>",
            f"Hostname : <code>{escape(server.hostname)}</code>",
            f"UUID     : <code>{escape(server.uuid)}</code>",
            "",
            "Server akan dihentikan, lalu <b>server dan seluruh storage-nya dihapus permanen</b>.",
            "Ketik hostname persis seperti di atas untuk melanjutkan.",
        ]
    )


def deletion_done(hostname: str, dry_run: bool) -> str:
    lines = ["<b>VPS dihapus</b>", f"Hostname : <code>{escape(hostname)}</code>"]
    if dry_run:
        lines.append("Mode DRY_RUN: tidak ada server nyata yang dihapus.")
    return "\n".join(lines)


def balance(
    account: AccountInfo,
    *,
    max_servers: int,
    active: int,
    currency: str,
    min_credits: float = 0.0,
) -> str:
    limits = account.resource_limits
    lines = [
        "<b>Akun</b>",
        f"Username : <code>{escape(account.username)}</code>",
        # Nominal saldo tidak ditampilkan (keputusan produk): cukup status.
        "Saldo    : <code>"
        + ("di bawah ambang minimum" if account.total_credits < min_credits else "cukup")
        + "</code>",
        f"VPS      : <code>{active}/{max_servers}</code>",
    ]
    if limits:
        cores = limits.get("cores")
        memory = limits.get("memory")
        storage = limits.get("storage_total")
        parts = []
        if cores is not None:
            parts.append(f"{cores} vCPU")
        if memory is not None:
            parts.append(format_memory(memory))
        if storage is not None:
            parts.append(f"{storage} GB storage")
        if parts:
            lines.append(f"Batas    : <code>{escape(' / '.join(parts))}</code>")
    if account.trial_mode:
        lines.append("Akun dalam mode trial.")
    if min_credits and account.total_credits < min_credits:
        lines += [
            "",
            f"Saldo di bawah minimum <code>{format_currency(min_credits, currency)}</code>: "
            "pembuatan VPS baru akan ditolak. Tambah kredit di hub.upcloud.com.",
        ]
    return "\n".join(lines)


def presets_list(presets: list[tuple[int, str, str, str, str, int]]) -> str:
    if not presets:
        return "\n".join(
            [
                "<b>Preset</b>",
                "Belum ada preset.",
                "Preset dibuat dari dashboard web pada halaman Preset.",
            ]
        )
    lines = ["<b>Preset</b>", "Pilih preset untuk membuat VPS. Konfirmasi tetap diminta."]
    return "\n".join(lines)


def preset_summary(name: str, zone: str, plan: str, os_title: str, storage_gb: int, estimate: CostEstimate) -> str:
    return "\n".join(
        [
            f"<b>Preset: {escape(name)}</b>",
            "",
            f"Zone    : <code>{escape(zone)}</code>",
            f"Plan    : <code>{escape(plan)}</code>",
            f"OS      : {escape(os_title)}",
            f"Storage : <code>{storage_gb} GB</code>",
            "",
            cost_breakdown(estimate),
        ]
    )


def error_message(message: str, detail: str | None = None) -> str:
    lines = ["<b>Tidak berhasil</b>", escape(message)]
    if detail:
        lines += ["", escape(detail)]
    return "\n".join(lines)


def server_hilang(hostname: str) -> str:
    """VPS yang tombolnya ditekan sudah tidak ada di UpCloud.

    Pesan ini sengaja menjelaskan *mengapa* tombol lama tidak berfungsi, bukan
    sekadar "tidak berhasil": pengguna biasanya menekan tombol dari pesan lama.
    """
    return "\n".join(
        [
            "<b>VPS itu sudah tidak ada</b>",
            "",
            "Pesan yang Anda tekan mungkin sudah lama. "
            f"VPS <code>{escape(hostname)}</code> tidak ditemukan di UpCloud sekarang.",
            "",
            "Daftar VPS di bawah sudah diperbarui — pilih lagi dari sana.",
        ]
    )


def action_done(action: str, server: ServerDetail, dry_run: bool) -> str:
    label = {"start_server": "VPS dinyalakan", "stop_server": "VPS dihentikan", "restart_server": "VPS di-restart"}.get(
        action, "Aksi selesai"
    )
    lines = [
        f"<b>{label}</b>",
        f"Hostname : <code>{escape(server.hostname)}</code>",
        f"Status   : {status_label(server.state)}",
    ]
    if server.public_ipv4:
        lines.append(f"IP       : <code>{escape(server.public_ipv4)}</code>")
    if dry_run:
        lines += ["", dry_run_notice(True)]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Multi-akun
# ---------------------------------------------------------------------------
def account_picker(choices: list, current_id: int | None) -> str:
    """Daftar akun yang bisa dipilih, dengan penanda akun aktif."""
    lines = ["<b>Pilih akun UpCloud</b>", ""]
    if not choices:
        lines.append("Belum ada akun aktif. Tambahkan akun lewat dashboard (halaman Akun).")
        return "\n".join(lines)
    for item in choices:
        tanda = " ✓" if item.id == current_id else ""
        status = "" if item.is_active else " (nonaktif)"
        bawaan = " · bawaan" if item.is_default else ""
        lines.append(f"<code>{escape(item.slug)}</code> — {escape(item.label)}{bawaan}{status}{tanda}")
    lines.append("")
    lines.append("Pilihan berlaku untuk chat ini dan semua perintah berikutnya.")
    return "\n".join(lines)


def account_switched(choice) -> str:
    return (
        f"Akun aktif sekarang: <b>{escape(choice.label)}</b> "
        f"(<code>{escape(choice.slug)}</code>)."
    )


def account_single_mode() -> str:
    return (
        "Instalasi ini memakai satu akun (MULTI_ACCOUNT_ENABLED=false). "
        "Aktifkan multi-akun di .env lalu tambahkan akun lewat dashboard."
    )


def account_current(choice) -> str:
    return f"Akun aktif: <b>{escape(choice.label)}</b> (<code>{escape(choice.slug)}</code>)"


def precheck_ringkas(precheck) -> str:
    """Keadaan nyata saat ini: berapa VPS, di mana batasnya.

    Dipakai saat pembuatan ditolak kuota. Menyuruh "muat ulang daftar" tanpa
    angka membuat pengguna menebak apa yang harus dihapus.
    """
    aktif = precheck.active_servers
    batas = precheck.max_servers
    lines = [
        "<b>Keadaan sekarang</b>",
        f"VPS aktif: <code>{aktif}</code> dari batas <code>{batas}</code>.",
    ]
    if aktif >= batas and batas > 0:
        lines += [
            "",
            "Hentikan atau hapus satu VPS lewat /list, atau naikkan "
            "<code>MAX_SERVERS</code> di <code>.env</code> lalu jalankan ulang aplikasi.",
        ]
    for problem in precheck.problems:
        lines += ["", f"• {escape(problem)}"]
    return "\n".join(lines)


def server_sudah_jadi(server: ServerDetail, spec) -> str:
    """Pembuatan **berhasil** walau pembacaan status sempat gagal.

    Ini kasus paling penting untuk kejujuran pesan: VPS sudah ada dan sedang
    berjalan, jadi pengguna tidak boleh disuruh mengulang pembuatan.
    """
    ip = server.primary_ip or "(IP belum tampil, cek /list sebentar lagi)"
    lines = [
        "<b>VPS sebenarnya sudah jadi</b>",
        "",
        "UpCloud sempat menolak pembacaan status, tetapi VPS-nya ada:",
        f"Nama    : <code>{escape(server.hostname)}</code>",
        f"UUID    : <code>{escape(server.uuid)}</code>",
        f"Zone    : <code>{escape(server.zone)}</code>",
        f"Plan    : <code>{escape(server.plan)}</code>",
        f"Status  : <code>{escape(server.state or '-')}</code>",
        f"IP      : <code>{escape(ip)}</code>",
        "",
        "Jangan buat ulang dari wizard — buka /list untuk mengelolanya.",
    ]
    return "\n".join(lines)



def plan_cari_prompt() -> str:
    return "\n".join(
        [
            "<b>Cari plan</b>",
            "",
            "Ketik nama atau angkanya. Contoh: <code>2xCPU-4GB</code>, "
            "<code>4gb</code>, <code>8core</code>.",
            "",
            "Menelusuri 190 plan tombol satu per satu tidak praktis, jadi "
            "pakai pencarian ini bila plan yang dicari tidak ada di halaman pertama.",
        ]
    )


def plan_hasil(kuery: str, jumlah: int) -> str:
    return "\n".join(
        [
            f"<b>Hasil pencarian: {escape(kuery)}</b>",
            f"<code>{jumlah}</code> plan cocok. Pilih satu untuk melihat "
            "rincian biaya di ringkasan sebelum membuat VPS.",
        ]
    )
