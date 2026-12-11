package com.personal.happygallery.adapter.in.web.notice.dto;

import com.personal.happygallery.domain.notice.Notice;
import com.personal.happygallery.domain.time.Clocks;
import io.swagger.v3.oas.annotations.media.Schema;
import java.time.OffsetDateTime;

public record NoticeListResponse(
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED) Long id,
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String title,
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED) boolean pinned,
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED) int viewCount,
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED) long version,
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED) OffsetDateTime createdAt
) {
    public static NoticeListResponse from(Notice n) {
        return new NoticeListResponse(
                n.getId(),
                n.getTitle(),
                n.isPinned(),
                n.getViewCount(),
                n.getVersion(),
                n.getCreatedAt().atZone(Clocks.SEOUL).toOffsetDateTime());
    }
}
