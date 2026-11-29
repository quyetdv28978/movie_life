# `srt2speech` v1.8.1 — vendored (pinned)

## Nguồn & Giấy phép

- **Package PyPI:** `srt2speech==1.8.1` (pin cứng đúng `1.8.1`).
- **Upstream GitHub:** `https://github.com/nbr23/srt2speech` trả HTTP **404** (không còn upstream để theo dõi, nên vendor nguyên bản sdist `srt2speech-1.8.1.tar.gz`).
- **Giấy phép:** **MIT** — xem file [`LICENSE`](LICENSE) (`Copyright (c) 2026 nbr23`, xác nhận từ `LICENSE` và `pyproject.toml` trong sdist; metadata PyPI JSON không ghi field `license`).
- **Dependencies runtime** (xem `pyproject.toml` trong thư mục này; không thêm vào core `movie-life` để giữ host stdlib-only): `pysubs2>=1.7`, `httpx>=0.27`, `typer>=0.12`, `pydub>=0.25`, `rich>=13.7`.

## Vai trò trong `movie_life`

- Là công cụ **PHỤ TRỢ** cho pipeline `movie_life`: bản nháp nhanh kiểm tra timing/sync, B-roll/dub thử, và lớp sync/mux (`hybrid` / `overflow` / `precise` + manifest + mux) khi cần.
- **Không thay thế giọng chính** (giọng chính vẫn là KorvaTTS / VieNeu).

## Quy định giọng Piper (`gopipertts`)

- **Được phép (thương mại):** chỉ dùng **`vi_VN-vais1000-medium`** (**CC BY 4.0**).
- **CẤM cho video kiếm tiền:** `vivos-x_low` (**CC BY-NC-SA 4.0**, phi thương mại).
- **KHÔNG dùng:** `25hours_single-low` (license **Unknown**).
