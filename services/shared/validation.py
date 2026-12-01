from datetime import date, datetime
import re
from uuid import UUID
from zoneinfo import ZoneInfo

from flask import jsonify, request


class InputError(Exception):
    def __init__(self, status=400, code="INVALID_REQUEST", detail="Invalid request"):
        super().__init__(detail)
        self.status, self.code, self.detail = status, code, detail


def body_fields(*fields):
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.keys() != set(fields):
        raise InputError()
    return body


def resource_id(value, status=404):
    try:
        if not isinstance(value, str) or not re.fullmatch(
            r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", value
        ):
            raise ValueError
        return UUID(value)
    except ValueError:
        raise InputError(status, "NOT_FOUND" if status == 404 else "INVALID_REQUEST",
                         "Resource not found" if status == 404 else "Invalid UUID") from None


def stay_dates(check_in, check_out, range_status):
    def parse(value):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        return date.fromisoformat(value)

    try:
        start, end = parse(check_in), parse(check_out)
    except ValueError:
        raise InputError(detail="Dates must be valid YYYY-MM-DD values") from None
    if start >= end:
        raise InputError(range_status, "INVALID_DATE_RANGE", "Check-out must be after check-in")
    return start, end


def hotel_today():
    return datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date()


def query_args(*allowed):
    for key, values in request.args.lists():
        if key not in allowed or len(values) != 1:
            raise InputError(detail="Unknown or repeated query parameter")
    return request.args


def query_int(args, key, minimum=1, maximum=None, default=None):
    raw = args.get(key)
    if raw is None:
        return default
    try:
        if not re.fullmatch(r"[0-9]+", raw):
            raise ValueError
        value = int(raw)
    except ValueError:
        raise InputError(detail=f"{key} must be an integer") from None
    if value < minimum or (maximum is not None and value > maximum):
        raise InputError(detail=f"{key} is outside its allowed range")
    return value


def pagination(args, maximum=None):
    return query_int(args, "page", default=1), query_int(args, "per_page", maximum=maximum, default=20)


def page_response(rows, page, per_page, serialize, total=None):
    if total is None:
        total = len(rows)
        offset = (page - 1) * per_page
        rows = rows[offset:offset + per_page]
    return jsonify(data=[serialize(row) for row in rows], pagination={
        "page": page, "per_page": per_page, "total": total,
        "total_pages": (total + per_page - 1) // per_page,
    })
