"""Phase 1 routes copied from the public and internal contracts."""

OPERATIONS = (
    ("submitReview", "POST", "/api/v1/reviews", "user"),
    ("listApprovedReviews", "GET", "/api/v1/hotels/<hotel_id>/reviews", None),
)
