# Cara merilis versi baru

Rilis = **satu tag Git**. Workflow `.github/workflows/release.yml` mengerjakan
sisanya: menjalankan tes, membangun image multi-arch, mendorongnya ke GHCR, dan
membuat GitHub Release dari `CHANGELOG.md`.

Total waktu ~8 menit, ~6 di antaranya menunggu GitHub Actions.

## 1. Naikkan versi

```bash
python -m scripts.bump_version minor     # 1.0.0 -> 1.1.0 (atau patch/major)
```

Skrip ini mengubah dua tempat sekaligus (`pyproject.toml` dan
`app/__init__.py`) **dan** menyisipkan kerangka bagian baru di `CHANGELOG.md`.
Kalau keduanya tidak sinkron, tes `tests/core/test_version.py` gagal — jadi
salah ketik tidak bisa lolos ke rilis.

Pilih angka:

| Perubahan | Naikkan |
|---|---|
| Perbaikan bug, tanpa perubahan cara pakai | `patch` |
| Fitur baru, kompatibel | `minor` |
| Perubahan yang memaksa pengguna mengubah konfigurasi | `major` |

## 2. Isi CHANGELOG

Buka `CHANGELOG.md`, isi bagian `## [x.y.z]` yang baru dibuat:

```markdown
## [1.1.0] — 2026-12-02

### Ditambahkan

- **Metrik Prometheus `/metrics`** ...

### Diperbaiki

- ...
```

Tulis untuk **pengguna**, bukan untuk mesin: apa yang berubah bagi mereka, dan
apa yang perlu mereka lakukan. Bagian ini menjadi isi GitHub Release apa adanya.

## 3. Commit dan jalankan tes

```bash
.venv/bin/pytest tests -q
git add -A && git commit -m "rilis v1.1.0"
git push
```

Tunggu CI hijau di branch. Jangan lanjutkan sebelum hijau — workflow rilis
memang mengulang tes, tetapi gagal di tahap itu berarti tag sudah terlanjur
dibuat.

## 4. Tag dan dorong

```bash
git tag -a v1.1.0 -m "autocrate-upcloud v1.1.0"
git push origin v1.1.0
```

Workflow rilis akan memeriksa **tag == pyproject == versi aplikasi**. Kalau
berbeda, rilis dibatalkan sebelum image dibangun.

## 5. Periksa hasilnya

```bash
gh run watch                       # tunggu 3 job hijau
gh release view v1.1.0             # catatan rilis
docker pull ghcr.io/iyudhistira484-maker/autocrate-upcloud:1.1.0
```

Image mendapat tiga tag: `1.1.0`, `1.1`, dan `latest`.

## Kalau salah tag

```bash
# hapus tag lokal + remote, lalu ulangi dari langkah 4
git tag -d v1.1.0
git push origin :refs/tags/v1.1.0
```

Kalau release sudah terbit, hapus juga:

```bash
gh release delete v1.1.0 --yes
```

**Jangan** memakai ulang nomor versi yang sudah pernah terbit ke GHCR: image
`1.1.0` yang sudah di-`pull` orang tidak akan ikut berubah di mesin mereka.

## Rilis pra-rilis

Tag dengan akhiran `-rc` atau `-beta` (mis. `v1.2.0-rc1`) otomatis ditandai
**pre-release** oleh workflow, dan tidak menimpa tag `latest`.

Versi di `pyproject.toml` harus sama persis dengan tag tanpa `v`:
`1.2.0-rc1`.
