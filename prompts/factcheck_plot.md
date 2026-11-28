# Prompt: Fact-Check Plot & Nhân Vật (movie_life)

## Nhiệm vụ
Đối chiếu kịch bản nháp với nguồn chuẩn (`Wikipedia` + `Wikidata` là nguồn chính, `TMDB` là phụ). Đánh dấu mọi chi tiết sai lệch, suy diễn quá đà, hoặc sai tên nhân vật/đạo diễn/năm phát hành.

## Đầu vào
- `draft_script`: Kịch bản nháp
- `wikipedia_extract`: Tóm tắt từ Wikipedia
- `wikidata_entity`: Thực thể Wikidata (năm phát hành `P577`, đạo diễn, IMDb/TMDB ID)
- `tmdb_overview`: Tóm tắt TMDB (`vi-VN` hoặc `en-US`)

## Quy tắc chấm
1. **PASS:** Mọi tên riêng, năm phát hành, vai trò nhân vật, và sự kiện cốt truyện khớp nguồn.
2. **FIX:** Có chi tiết sai hoặc chưa xác minh được -> liệt kê từng lỗi kèm câu sửa ngắn gọn.
3. **BLOCK:** Kịch bản nhầm phim, bịa kết thúc, hoặc vi phạm cổng bản quyền (chỉ tóm tắt nguyên văn không có bình luận).

## Đầu ra JSON
```json
{
  "verdict": "PASS | FIX | BLOCK",
  "issues": [
    {"claim": "...", "source_fact": "...", "suggested_fix": "..."}
  ],
  "verified_facts": ["..."]
}
```
