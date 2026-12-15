const fs = require("node:fs");
const path = require("node:path");
const { parse } = require("yaml");

const contract = parse(
  fs.readFileSync(
    path.join(__dirname, "../../docs/contracts/openapi-public.yaml"),
    "utf8",
  ),
);
const operations = new Map();
for (const [route, resource] of Object.entries(contract.paths)) {
  for (const [method, operation] of Object.entries(resource)) {
    if (operation.operationId)
      operations.set(operation.operationId, { route, method, operation });
  }
}

const names = [
  "Authentication",
  "Hotels",
  "Rooms",
  "Bookings",
  "Security",
  "Validation",
  "Business Rules",
  "Reviews",
];
const folders = Object.fromEntries(
  names.map((name) => [name, { name, item: [] }]),
);
const schemas = {};
const expectations = {};

function resolveSchema(schema) {
  if (Array.isArray(schema)) return schema.map(resolveSchema);
  if (!schema || typeof schema !== "object") return schema;
  if (schema.$ref) {
    const match = /^#\/components\/schemas\/(\w+)$/.exec(schema.$ref);
    const referenced = match && contract.components.schemas[match[1]];
    if (!referenced)
      throw new Error(`Unsupported schema reference: ${schema.$ref}`);
    return resolveSchema(referenced);
  }
  if (schema.nullable === true && typeof schema.type === "string") {
    const { nullable, type, ...constraints } = schema;
    return { ...resolveSchema(constraints), type: [type, "null"] };
  }
  if (
    "nullable" in schema ||
    typeof schema.exclusiveMinimum === "boolean" ||
    typeof schema.exclusiveMaximum === "boolean"
  ) {
    throw new Error(
      "This Core schema requires conversion from OpenAPI to JSON Schema",
    );
  }
  return Object.fromEntries(
    Object.entries(schema).map(([key, value]) => [key, resolveSchema(value)]),
  );
}

function normalizeLineEndings(text) {
  return text.replace(/\r\n/g, "\n");
}

function event(listen, source) {
  return {
    listen,
    script: {
      type: "text/javascript",
      exec: normalizeLineEndings(source).split("\n"),
    },
  };
}

function add(folder, name, id, status, options = {}) {
  const { route, method, operation } = operations.get(id);
  const content = operation.responses[status]?.content;
  const [media, { schema } = {}] = Object.entries(content || {})[0] || [];
  const ref = schema?.$ref?.split("/").at(-1) ?? id + status;
  if (!schema || expectations[name])
    throw new Error(`Missing contract response or duplicate name: ${name}`);
  if (!schemas[ref]) schemas[ref] = resolveSchema(schema);
  expectations[name] = { status, media, schema: ref, code: options.code };

  const headers = [
    { key: "Accept", value: "application/json, application/problem+json" },
  ];
  if (options.token)
    headers.push({
      key: "Authorization",
      value: `Bearer {{${options.token}}}`,
    });
  if (options.key)
    headers.push({ key: "Idempotency-Key", value: `{{${options.key}}}` });
  const request = {
    method: method.toUpperCase(),
    header: headers,
    url:
      "{{base_url}}" +
      route.replace(
        /\{(\w+)\}/g,
        (_, key) => `{{${options.params?.[key] || key}}}`,
      ) +
      (options.query ? `?${options.query}` : ""),
    description: `OpenAPI operation: ${id}. Expected HTTP ${status}.`,
  };
  if (options.body) {
    headers.push({ key: "Content-Type", value: "application/json" });
    request.body = {
      mode: "raw",
      raw: JSON.stringify(options.body, null, 2),
      options: { raw: { language: "json" } },
    };
  }
  const scripts = [];
  if (options.before) {
    scripts.push(event("prerequest", `(${options.before.toString()})();`));
  }
  let checks = buildCommonChecks(expectations[name]);
  if (options.check) {
    checks += `
if (pm.response.code === ${status}) {
  const get = (key) => pm.collectionVariables.get(key);
  const put = (key, value) => pm.collectionVariables.set(key, value);
  const read = (key) => JSON.parse(get(key));
  const header = (name) => pm.response.headers.get(name);
  const test = (name, check) => pm.test(name, check);
  (${options.check.toString()})(pm.response.json(), { get, put, read, header, test });
}`;
  }
  scripts.push(event("test", checks));
  folders[folder].item.push({
    name,
    request,
    ...(scripts.length ? { event: scripts } : {}),
  });
}

const register = {
  email: "{{email}}",
  password: "{{password}}",
  full_name: "HotelGenie QA",
};
const login = { email: "{{email}}", password: "{{password}}" };
const booking = {
  room_id: "{{room_id}}",
  check_in: "{{check_in}}",
  check_out: "{{check_out}}",
  guests: 2,
};
const cancel = { status: "cancelled" };
const owner = "access_token";
const second = "second_user_token";
const key = "idempotency_key";
const otherKey = "other_idempotency_key";

add(
  "Authentication",
  "Register owner with normalized email",
  "registerUser",
  201,
  {
    body: { ...register, email: " {{registration_email}} " },
    before: () => {
      const guid = () => pm.variables.replaceIn("{{$guid}}");
      const values = pm.collectionVariables;
      const runId = guid();
      const email = `qa-${runId}@example.com`;
      const localDay = new Date(Date.now() + 7 * 60 * 60 * 1000);
      localDay.setUTCHours(0, 0, 0, 0);
      const offset = 14 + (parseInt(runId.slice(0, 6), 16) % 280);
      const date = (days) =>
        new Date(localDay.getTime() + days * 86400000)
          .toISOString()
          .slice(0, 10);
      for (const [name, value] of Object.entries({
        email,
        registration_email: email.toUpperCase(),
        password: `qa-${guid()}`,
        second_email: `qa-${guid()}@example.com`,
        second_password: `qa-${guid()}`,
        missing_id: guid(),
        idempotency_key: guid(),
        other_idempotency_key: guid(),
        check_in: date(offset),
        check_out: date(offset + 2),
        nights: 2,
        past_in: date(-3),
        past_out: date(-1),
        access_token: "",
        second_user_token: "",
        booking_id: "",
        hotel_id: "",
        room_id: "",
      }))
        values.set(name, value);
    },
    check: (body, { get, put, test }) => {
      test("Email is normalized and registration returns the requested customer profile", () => {
        pm.expect(body.email).to.equal(get("email"));
        pm.expect(body.full_name).to.equal("HotelGenie QA");
        pm.expect(body.role).to.equal("customer");
      });
      put("profile", JSON.stringify(body));
    },
  },
);
add(
  "Authentication",
  "Reject registration missing fields",
  "registerUser",
  400,
  {
    body: { email: "{{email}}" },
    code: "INVALID_REQUEST",
  },
);
add("Authentication", "Reject duplicate email", "registerUser", 409, {
  body: register,
  code: "EMAIL_ALREADY_EXISTS",
});
add("Authentication", "Login as owner", "issueToken", 200, {
  body: login,
  check: (body, { put, header, test }) => {
    test("Login issues a JWT and disables caching", () => {
      pm.expect(/^[^.]+\.[^.]+\.[^.]+$/.test(body.access_token)).to.equal(true);
      pm.expect(header("Cache-Control")).to.equal("no-store");
    });
    put("access_token", body.access_token);
  },
});
add("Authentication", "Reject wrong credentials", "issueToken", 401, {
  body: { ...login, password: "wrong-{{password}}" },
  code: "INVALID_CREDENTIALS",
});
add("Authentication", "Get owner profile", "getCurrentUser", 200, {
  token: owner,
  check: (body, { read, test }) =>
    test("Token resolves to the registered owner", () => {
      pm.expect(body).to.deep.equal(read("profile"));
    }),
});
add("Authentication", "Reject profile without JWT", "getCurrentUser", 401, {
  code: "UNAUTHORIZED",
});
add(
  "Authentication",
  "Reject profile with invalid JWT",
  "getCurrentUser",
  401,
  {
    token: "invalid_token",
    code: "UNAUTHORIZED",
  },
);
add("Authentication", "Register independent second user", "registerUser", 201, {
  body: {
    email: "{{second_email}}",
    password: "{{second_password}}",
    full_name: "HotelGenie QA Second",
  },
  check: (body, { get, read, put, test }) => {
    test("Second account has a distinct identity", () => {
      pm.expect(body.id).not.to.equal(read("profile").id);
      pm.expect(body.email).to.equal(get("second_email"));
    });
    put("second_profile", JSON.stringify(body));
  },
});
add("Authentication", "Login as second user", "issueToken", 200, {
  body: { email: "{{second_email}}", password: "{{second_password}}" },
  check: (body, { get, put, header, test }) => {
    test("Second account receives its own uncached token", () => {
      pm.expect(body.access_token !== get("access_token")).to.equal(true);
      pm.expect(header("Cache-Control")).to.equal("no-store");
    });
    put("second_user_token", body.access_token);
  },
});

add("Hotels", "List hotels and discover seeded hotel", "listHotels", 200, {
  query: "sort=name",
  check: (body, { put, test }) => {
    test("Seeded catalog has at least two distinct hotels for pagination", () => {
      pm.expect(body.data).to.have.length.at.least(2);
      pm.expect(new Set(body.data.map((hotel) => hotel.id)).size).to.equal(
        body.data.length,
      );
      pm.expect(body.pagination.total).to.be.at.least(body.data.length);
    });
    const hotel = body.data[0];
    if (hotel) {
      put("hotel", JSON.stringify(hotel));
      put("hotel_id", hotel.id);
      put("hotel_city", encodeURIComponent(hotel.city.toUpperCase()));
    }
    put("hotel_total", body.pagination.total);
  },
});
add("Hotels", "Get hotel detail", "getHotel", 200, {
  check: (body, { read, test }) =>
    test("Hotel detail matches catalog data", () => {
      pm.expect(body).to.deep.equal(read("hotel"));
    }),
});
add("Hotels", "Filter hotels by city and guest count", "listHotels", 200, {
  query: "city={{hotel_city}}&guests=2",
  check: (body, { get, read, test }) =>
    test("Supported filters keep the selected city and eligible hotel", () => {
      pm.expect(
        body.data.some((hotel) => hotel.id === get("hotel_id")),
      ).to.equal(true);
      pm.expect(
        body.data.every(
          (hotel) =>
            hotel.city.toLowerCase() === read("hotel").city.toLowerCase(),
        ),
      ).to.equal(true);
    }),
});
add("Hotels", "Read first hotel page", "listHotels", 200, {
  query: "sort=name&page=1&per_page=1",
  check: (body, { get, read, test }) =>
    test("Page one is stable with size one and correct totals", () => {
      pm.expect(body.data).to.deep.equal([read("hotel")]);
      pm.expect(body.pagination).to.deep.equal({
        page: 1,
        per_page: 1,
        total: Number(get("hotel_total")),
        total_pages: Number(get("hotel_total")),
      });
    }),
});
add("Hotels", "Read second hotel page", "listHotels", 200, {
  query: "sort=name&page=2&per_page=1",
  check: (body, { get, test }) =>
    test("Page two returns a different hotel with the same total", () => {
      pm.expect(body.data).to.have.lengthOf(1);
      pm.expect(body.data[0].id).not.to.equal(get("hotel_id"));
      pm.expect(body.pagination.page).to.equal(2);
      pm.expect(body.pagination.total).to.equal(Number(get("hotel_total")));
    }),
});
add("Hotels", "Hotel not found", "getHotel", 404, {
  params: { hotel_id: "missing_id" },
  code: "NOT_FOUND",
});

const dates = "check_in={{check_in}}&check_out={{check_out}}";
add(
  "Rooms",
  "List available rooms and discover booking room",
  "listHotelRooms",
  200,
  {
    query: `guests=2&${dates}`,
    check: (body, { get, put, test }) => {
      test("Available rooms belong to the hotel, are active and fit two guests", () => {
        pm.expect(body.data).not.to.be.empty;
        pm.expect(
          body.data.every(
            (room) =>
              room.hotel_id === get("hotel_id") &&
              room.active &&
              room.capacity >= 2,
          ),
        ).to.equal(true);
      });
      const room = body.data[0];
      if (room) {
        put("room_id", room.id);
        put("room", JSON.stringify(room));
        put("room_price", room.price_per_night_vnd);
      }
    },
  },
);
add("Rooms", "Get room detail", "getRoom", 200, {
  check: (body, { read, test }) =>
    test("Room detail matches the selected room", () => {
      pm.expect(body).to.deep.equal(read("room"));
    }),
});
add("Rooms", "Filter rooms by nightly price", "listHotelRooms", 200, {
  query: `guests=2&max_price_vnd={{room_price}}&${dates}`,
  check: (body, { get, test }) =>
    test("Room price filter keeps only rooms at or below the cap", () => {
      pm.expect(body.data.some((room) => room.id === get("room_id"))).to.equal(
        true,
      );
      pm.expect(
        body.data.every(
          (room) => room.price_per_night_vnd <= Number(get("room_price")),
        ),
      ).to.equal(true);
    }),
});
add("Rooms", "Room not found", "getRoom", 404, {
  params: { room_id: "missing_id" },
  code: "NOT_FOUND",
});
add("Rooms", "Room list for missing hotel", "listHotelRooms", 404, {
  params: { hotel_id: "missing_id" },
  code: "NOT_FOUND",
});

add("Bookings", "Create booking as owner", "createBooking", 201, {
  token: owner,
  key,
  body: booking,
  check: (body, { get, read, put, header, test }) => {
    test("Confirmed booking snapshots owner, room, dates, guests and total price", () => {
      pm.expect(body.user_id).to.equal(read("profile").id);
      pm.expect(body.room_id).to.equal(get("room_id"));
      pm.expect(body.check_in).to.equal(get("check_in"));
      pm.expect(body.check_out).to.equal(get("check_out"));
      pm.expect(body.guests).to.equal(2);
      pm.expect(body.status).to.equal("confirmed");
      pm.expect(body.total_price_vnd).to.equal(
        read("room").price_per_night_vnd * Number(get("nights")),
      );
    });
    test("Creation returns the correct Location", () => {
      pm.expect(header("Location")).to.equal(`/api/v1/bookings/${body.id}`);
    });
    put("booking_id", body.id);
    put("created_booking", JSON.stringify(body));
  },
});
add("Bookings", "List owner bookings with pagination", "listMyBookings", 200, {
  token: owner,
  query: "page=1&per_page=1",
  check: (body, { read, test }) =>
    test("New owner has exactly one booking and one page", () => {
      pm.expect(body.data).to.deep.equal([read("created_booking")]);
      pm.expect(body.pagination).to.deep.equal({
        page: 1,
        per_page: 1,
        total: 1,
        total_pages: 1,
      });
    }),
});
add("Bookings", "Get owner booking detail", "getMyBooking", 200, {
  token: owner,
  check: (body, { read, test }) =>
    test("Booking detail matches the creation snapshot", () => {
      pm.expect(body).to.deep.equal(read("created_booking"));
    }),
});

add("Security", "Reject booking creation without JWT", "createBooking", 401, {
  key: otherKey,
  body: booking,
  code: "UNAUTHORIZED",
});
add("Security", "Reject booking list without JWT", "listMyBookings", 401, {
  code: "UNAUTHORIZED",
});
add(
  "Security",
  "Second token resolves to second account",
  "getCurrentUser",
  200,
  {
    token: second,
    check: (body, { read, test }) =>
      test("Second token belongs to the second user", () => {
        pm.expect(body).to.deep.equal(read("second_profile"));
      }),
  },
);
add("Security", "Hide owner booking from second user", "getMyBooking", 404, {
  token: second,
  code: "NOT_FOUND",
});
add(
  "Security",
  "Prevent second user from cancelling owner booking",
  "cancelMyBooking",
  404,
  {
    token: second,
    body: cancel,
    code: "NOT_FOUND",
  },
);
add(
  "Security",
  "Second user booking list excludes owner records",
  "listMyBookings",
  200,
  {
    token: second,
    check: (body, { test }) =>
      test("New second user has no bookings", () => {
        pm.expect(body.data).to.deep.equal([]);
        pm.expect(body.pagination.total).to.equal(0);
        pm.expect(body.pagination.total_pages).to.equal(0);
      }),
  },
);

add("Validation", "Reject unsupported hotel sort", "listHotels", 400, {
  query: "sort=unsupported",
  code: "INVALID_REQUEST",
});
add("Validation", "Reject hotel page size above maximum", "listHotels", 400, {
  query: "per_page=101",
  code: "INVALID_REQUEST",
});
add("Validation", "Reject zero guests in room search", "listHotelRooms", 400, {
  query: "guests=0",
  code: "INVALID_REQUEST",
});
add("Validation", "Reject inverted room price bounds", "listHotelRooms", 400, {
  query: "min_price_vnd=500&max_price_vnd=1",
  code: "INVALID_PRICE_RANGE",
});
add("Validation", "Reject incomplete booking payload", "createBooking", 400, {
  token: owner,
  key: otherKey,
  body: { room_id: "{{room_id}}" },
  code: "INVALID_REQUEST",
});
add(
  "Validation",
  "Reject booking without idempotency key",
  "createBooking",
  400,
  {
    token: owner,
    body: booking,
    code: "INVALID_REQUEST",
  },
);
add("Validation", "Reject empty booking date range", "createBooking", 422, {
  token: owner,
  key: otherKey,
  body: { ...booking, check_out: "{{check_in}}" },
  code: "INVALID_DATE_RANGE",
});
add("Validation", "Reject booking in the past", "createBooking", 422, {
  token: owner,
  key: otherKey,
  body: { ...booking, check_in: "{{past_in}}", check_out: "{{past_out}}" },
  code: "PAST_CHECK_IN",
});
add("Validation", "Reject booking for nonexistent room", "createBooking", 404, {
  token: owner,
  key: otherKey,
  body: { ...booking, room_id: "{{missing_id}}" },
  code: "NOT_FOUND",
});
add("Validation", "Booking not found for owner", "getMyBooking", 404, {
  token: owner,
  params: { booking_id: "missing_id" },
  code: "NOT_FOUND",
});
add("Validation", "Reject zero booking page", "listMyBookings", 400, {
  token: owner,
  query: "page=0",
  code: "INVALID_REQUEST",
});
const bookingLimit = operations
  .get("listMyBookings")
  .operation.parameters.find((param) => param.name === "per_page")
  .schema.maximum;
add(
  "Validation",
  "Accept booking page size at OpenAPI maximum",
  "listMyBookings",
  200,
  {
    token: owner,
    query: `per_page=${bookingLimit}`,
    check: (body, { read, test }) =>
      test("Booking is returned intact at the maximum page size", () => {
        pm.expect(body.data).to.deep.equal([read("created_booking")]);
        pm.expect(body.pagination.per_page).to.equal(
          Number(pm.request.url.query.get("per_page")),
        );
        pm.expect(body.pagination.total).to.equal(1);
      }),
  },
);
add(
  "Validation",
  "Reject booking page size above OpenAPI maximum",
  "listMyBookings",
  400,
  {
    token: owner,
    query: `per_page=${bookingLimit + 1}`,
    code: "INVALID_REQUEST",
  },
);

const checkReplay = (body, { read, header, test }) =>
  test("Replay returns the original body, Location and marker", () => {
    const original = read("created_booking");
    pm.expect(body).to.deep.equal(original);
    pm.expect(header("Location")).to.equal(`/api/v1/bookings/${original.id}`);
    pm.expect(header("Idempotent-Replayed")).to.equal("true");
  });
add("Business Rules", "Replay booking creation", "createBooking", 201, {
  token: owner,
  key,
  body: booking,
  check: checkReplay,
});
add(
  "Business Rules",
  "Reject idempotency key with changed payload",
  "createBooking",
  409,
  {
    token: owner,
    key,
    body: { ...booking, guests: 1 },
    code: "IDEMPOTENCY_KEY_REUSED",
  },
);
add(
  "Business Rules",
  "Reject overlapping booking with fresh key",
  "createBooking",
  409,
  {
    token: owner,
    key: otherKey,
    body: booking,
    code: "BOOKING_OVERLAP",
  },
);
add(
  "Business Rules",
  "Confirmed booking hides room from availability",
  "listHotelRooms",
  200,
  {
    query: `guests=2&${dates}`,
    check: (body, { get, test }) =>
      test("Booked room is absent for the same interval", () => {
        pm.expect(
          body.data.some((room) => room.id === get("room_id")),
        ).to.equal(false);
      }),
  },
);
add("Business Rules", "Owner cancels booking", "cancelMyBooking", 200, {
  token: owner,
  body: cancel,
  check: (body, { read, put, test }) => {
    test("Cancellation changes status and preserves the Booking snapshot", () => {
      pm.expect(body).to.deep.equal({
        ...read("created_booking"),
        status: "cancelled",
      });
    });
    put("cancelled_booking", JSON.stringify(body));
  },
});
add("Business Rules", "Replay cancellation", "cancelMyBooking", 200, {
  token: owner,
  body: cancel,
  check: (body, { read, test }) =>
    test("Repeated cancellation returns the same cancelled resource", () => {
      pm.expect(body).to.deep.equal(read("cancelled_booking"));
    }),
});
add(
  "Business Rules",
  "Cancellation releases room availability",
  "listHotelRooms",
  200,
  {
    query: `guests=2&${dates}`,
    check: (body, { read, test }) =>
      test("The original room returns to availability", () => {
        pm.expect(body.data).to.deep.include(read("room"));
      }),
  },
);
add(
  "Business Rules",
  "Replay creation after cancellation",
  "createBooking",
  201,
  {
    token: owner,
    key,
    body: booking,
    check: checkReplay,
  },
);
add(
  "Business Rules",
  "Verify cancelled booking is still the only owner booking",
  "listMyBookings",
  200,
  {
    token: owner,
    check: (body, { read, test }) =>
      test("Failures and replays did not add a second booking or reactivate it", () => {
        pm.expect(body.data).to.deep.equal([read("cancelled_booking")]);
        pm.expect(body.pagination.total).to.equal(1);
      }),
  },
);

// The Core suite creates and cancels this booking before the Review checks.
const cancelledReview = {
  booking_id: "{{booking_id}}",
  hotel_id: "{{hotel_id}}",
  rating: 5,
  content: "Excellent stay",
};
add("Reviews", "Require login for private review history", "listMyReviews", 401, {
  code: "UNAUTHORIZED",
});
add("Reviews", "Require booking_id when submitting a review", "submitReview", 400, {
  token: owner,
  code: "INVALID_REQUEST",
  body: { hotel_id: "{{hotel_id}}", rating: 5, content: "Excellent stay" },
});
add("Reviews", "Reject review for a cancelled booking", "submitReview", 409, {
  token: owner,
  code: "BOOKING_NOT_ELIGIBLE",
  body: cancelledReview,
});
add("Reviews", "Read private review history for the new account", "listMyReviews", 200, {
  token: owner,
  check: (body, { test }) =>
    test("Rejected submissions leave the private history empty", () => {
      pm.expect(body.data).to.deep.equal([]);
      pm.expect(pm.response.headers.get("Cache-Control")).to.equal("private, no-store");
    }),
});
add("Reviews", "Read approved reviews for a hotel", "listApprovedReviews", 200, {
  check: (body, { test }) =>
    test("Public reviews omit booking IDs", () => {
      pm.expect(body.data.every((review) => !Object.hasOwn(review, "booking_id"))).to.equal(true);
    }),
});

function buildCommonChecks(expected) {
  const responseSchemas = {
    [expected.schema]: schemas[expected.schema],
  };

  return `
const expected = ${JSON.stringify(expected)};
const schemas = ${JSON.stringify(responseSchemas)};
pm.test("HTTP " + expected.status, () => pm.response.to.have.status(expected.status));
const media = (pm.response.headers.get("Content-Type") || "").split(";")[0].trim().toLowerCase();
pm.test("Content-Type " + expected.media, () => pm.expect(media).to.equal(expected.media));
pm.test("OpenAPI schema " + expected.schema, () => pm.response.to.have.jsonSchema(schemas[expected.schema]));
if (expected.code && pm.response.code === expected.status && media === expected.media) {
  pm.test("Problem code, status and request ID match the response", () => {
    const problem = pm.response.json();
    pm.expect(problem.code).to.equal(expected.code);
    pm.expect(problem.status).to.equal(expected.status);
    pm.expect(problem.request_id).to.be.a("string").and.not.be.empty;
    pm.expect(problem.request_id).to.equal(pm.response.headers.get("X-Request-ID"));
  });
}
if (expected.status === 401) {
  pm.test("401 includes the Bearer challenge", () => pm.expect(pm.response.headers.get("WWW-Authenticate")).to.equal("Bearer"));
}
`.trim();
}

const variables = [
  ["base_url", "http://127.0.0.1:8080"],
  ["invalid_token", "not-a-jwt"],
  ...[
    "access_token",
    "second_user_token",
    "hotel_id",
    "room_id",
    "booking_id",
    "idempotency_key",
    "check_in",
    "check_out",
  ].map((key) => [key, ""]),
];
const collection = {
  info: {
    name: "HotelGenie Core API",
    description:
      "Generated from generate-collection.cjs and the Core and Review responses in the public OpenAPI contract.",
    schema:
      "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
  },
  variable: variables.map(([key, value]) => ({ key, value })),
  item: Object.values(folders),
};

const destination = path.join(
  __dirname,
  "hotelgenie-core.postman_collection.json",
);
const output = `${JSON.stringify(collection, null, 2)}\n`;
if (process.argv.includes("--check")) {
  if (normalizeLineEndings(fs.readFileSync(destination, "utf8")) !== output) {
    throw new Error("Collection is stale. Run npm run generate.");
  }
} else {
  fs.writeFileSync(destination, output);
}
console.log(
  `${Object.keys(expectations).length} requests across ${names.length} folders`,
);
